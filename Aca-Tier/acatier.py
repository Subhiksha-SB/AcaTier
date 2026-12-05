import hashlib
import json
import re
import smtplib
import sqlite3
import ssl
from email.message import EmailMessage
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title='AcaTier — Academic Performance Portal',
    page_icon='🎓',
    layout='wide',
    initial_sidebar_state='collapsed',
)

DB = Path(__file__).with_name('acatier.db')
with sqlite3.connect(DB) as con:
    con.execute(
        '''CREATE TABLE IF NOT EXISTS results (
            reg TEXT, semester INTEGER, name TEXT, department TEXT, parent TEXT,
            papers TEXT, percentage REAL, sgpa REAL, credits INTEGER, points REAL,
            status TEXT, sent INTEGER DEFAULT 0, PRIMARY KEY(reg, semester)
        )'''
    )
    con.execute(
        'CREATE TABLE IF NOT EXISTS curriculum (department TEXT, semester INTEGER, papers TEXT NOT NULL, PRIMARY KEY(department, semester))'
    )


def curricula():
    with sqlite3.connect(DB) as con:
        return {
            (d, sem): json.loads(p)
            for d, sem, p in con.execute(
                'SELECT department, semester, papers FROM curriculum ORDER BY department, semester'
            )
        }


def grade(mark):
    for minimum, letter, point in [(90, 'O', 10), (80, 'A+', 9), (70, 'A', 8), (60, 'B+', 7), (50, 'B', 6)]:
        if mark >= minimum:
            return letter, point
    return 'F', 0


def calculate(papers):
    if not 1 <= len(papers) <= 10:
        raise ValueError('Select between 1 and 10 subjects.')
    credits = sum(p['credits'] for p in papers)
    points = sum(p['credits'] * grade(p['marks'])[1] for p in papers)
    return (
        sum(p['marks'] for p in papers) / len(papers),
        points / credits,
        credits,
        points,
        'PASS' if all(p['marks'] >= 50 for p in papers) else 'FAIL',
    )


def records():
    with sqlite3.connect(DB) as con:
        return pd.read_sql_query('SELECT * FROM results ORDER BY sgpa DESC, percentage DESC', con)


def cgpa(reg, semester):
    with sqlite3.connect(DB) as con:
        points, credits, count = con.execute(
            'SELECT SUM(points), SUM(credits), COUNT(*) FROM results WHERE reg=? AND semester<=?',
            (reg, semester),
        ).fetchone()
    if not credits:
        return 0.0, count
    return points / credits, count


def class_rank(reg, department, semester):
    with sqlite3.connect(DB) as con:
        rows = con.execute(
            'SELECT reg, sgpa, percentage FROM results WHERE department=? AND semester=? ORDER BY sgpa DESC, percentage DESC',
            (department, int(semester)),
        ).fetchall()
    if not rows:
        return 1, 1
    target = next(((round(s, 6), round(p, 6)) for r, s, p in rows if r == reg), None)
    if target is None:
        return len(rows), len(rows)
    rank = 1 + sum(1 for _, s, p in rows if (round(s, 6), round(p, 6)) > target)
    return rank, len(rows)


def performance_tier(percentage, status):
    if status == 'FAIL':
        return 'Needs Attention', '#f87171', 'linear-gradient(90deg, #ef4444, #f87171)'
    if percentage >= 85:
        return 'Excellent ⭐', '#4ade80', 'linear-gradient(90deg, #16a34a, #4ade80)'
    if percentage >= 75:
        return 'Very Good 🌟', '#38bdf8', 'linear-gradient(90deg, #0284c7, #38bdf8)'
    if percentage >= 60:
        return 'Good 👍', '#60a5fa', 'linear-gradient(90deg, #2563eb, #60a5fa)'
    return 'Satisfactory', '#fbbf24', 'linear-gradient(90deg, #d97706, #fbbf24)'


def mark_pill_style(marks):
    if marks >= 80:
        return 'rgba(34, 197, 94, 0.14)', 'rgba(34, 197, 94, 0.38)', '#4ade80'
    if marks >= 60:
        return 'rgba(56, 189, 248, 0.14)', 'rgba(56, 189, 248, 0.38)', '#38bdf8'
    if marks >= 50:
        return 'rgba(245, 158, 11, 0.14)', 'rgba(245, 158, 11, 0.38)', '#fbbf24'
    return 'rgba(239, 68, 68, 0.14)', 'rgba(239, 68, 68, 0.38)', '#f87171'


def subject_icon(subject_name):
    name = subject_name.lower()
    rules = [
        (('math', 'calc', 'algebra', 'stat', 'prob', 'discrete'), '🧮'),
        (('phys', 'mech', 'optic', 'quantum', 'thermo', 'electr'), '⚡'),
        (('chem', 'organic', 'polymer', 'biochem'), '🧪'),
        (('bio', 'botany', 'zoology', 'genet', 'micro', 'life'), '🌿'),
        (('english', 'comm', 'literature', 'writing'), '🔤'),
        (('tamil', 'french', 'hindi', 'sanskrit', 'german', 'lang'), '🌐'),
        (('comp', 'program', 'code', 'python', 'java', 'algo', 'data', 'ai', 'ml', 'cloud', 'cyber', 'web', 'db', 'software', 'os', 'network'), '💻'),
        (('econ', 'account', 'finan', 'market', 'manage', 'business'), '📈'),
    ]
    for keywords, icon in rules:
        if any(k in name for k in keywords):
            return icon
    return '📘'


def report(row):
    cumulative, count = cgpa(row['reg'], int(row['semester']))
    rank, total_students = class_rank(row['reg'], row['department'], int(row['semester']))
    papers = json.loads(row['papers'])
    lines = [
        'AcaTier | Academic Performance Report',
        f"Student: {row['name']}",
        f"Register number: {row['reg']}",
        f"Department: {row['department']}",
        f"Semester: {row['semester']}",
        f"Class Rank: #{rank} of {total_students}",
        '',
        'Subject | Marks / 100 | Credits | Grade',
    ]
    for p in papers:
        lines.append(f"{p.get('code', '')} {p['subject']} | {p['marks']} | {p['credits']} | {grade(p['marks'])[0]}")
    lines += [
        '',
        f"Total: {sum(p['marks'] for p in papers)}/{100 * len(papers)}",
        f"Percentage: {row['percentage']:.2f}%",
        f"SGPA: {row['sgpa']:.2f}",
        f"CGPA: {cumulative:.2f} ({count} recorded semesters)",
        f"Result: {row['status']}",
        'CGPA is provisional if any earlier semester is missing.',
        'Regards, Academic Department',
    ]
    return '\n'.join(lines)


def report_subject_line(row):
    return f"📊 Report Card — {row['name']} | Sem {int(row['semester'])} ({row['department']}) | AcaTier"


def report_html(row):
    papers = json.loads(row['papers'])
    cumulative, count = cgpa(row['reg'], int(row['semester']))
    rank, total_students = class_rank(row['reg'], row['department'], int(row['semester']))
    total_marks = sum(p['marks'] for p in papers)
    max_marks = 100 * len(papers)
    pct = float(row['percentage'])
    sgpa_val = float(row['sgpa'])
    status = str(row['status'])
    tier_label, tier_color, bar_gradient = performance_tier(pct, status)

    pct_color = '#4ade80' if status == 'PASS' else '#f87171'
    status_bg = 'rgba(34, 197, 94, 0.14)' if status == 'PASS' else 'rgba(239, 68, 68, 0.14)'
    status_border = 'rgba(34, 197, 94, 0.35)' if status == 'PASS' else 'rgba(239, 68, 68, 0.35)'
    bar_width = min(max(pct, 0.0), 100.0)

    subject_rows_html = []
    for idx, p in enumerate(papers):
        bg, border, fg = mark_pill_style(p['marks'])
        letter, _ = grade(p['marks'])
        icon = subject_icon(p['subject'])
        row_border = 'border-bottom:1px solid #1e293b;' if idx < len(papers) - 1 else ''
        code_text = escape(str(p.get('code', '')).strip())
        subj_text = escape(str(p['subject']))
        credits_val = int(p['credits'])
        meta_line = f'{code_text} &bull; {credits_val} Cr &bull; Grade {escape(letter)}' if code_text else f'{credits_val} Cr &bull; Grade {escape(letter)}'
        subject_rows_html.append(
            f"""
            <tr>
              <td style="padding:13px 16px;{row_border}vertical-align:middle;">
                <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%">
                  <tr>
                    <td width="34" valign="middle" style="padding-right:10px;">
                      <div style="width:28px;height:28px;line-height:28px;text-align:center;border-radius:8px;background:#172238;border:1px solid #263552;font-size:14px;">{icon}</div>
                    </td>
                    <td valign="middle">
                      <div style="font-size:14px;font-weight:600;color:#f1f5f9;line-height:1.3;">{subj_text}</div>
                      <div style="font-size:11px;color:#94a3b8;margin-top:2px;">{meta_line}</div>
                    </td>
                  </tr>
                </table>
              </td>
              <td align="right" valign="middle" style="padding:13px 16px;{row_border}white-space:nowrap;">
                <span style="display:inline-block;padding:5px 12px;border-radius:999px;background:{bg};border:1px solid {border};color:{fg};font-size:13px;font-weight:700;font-family:'SFMono-Regular',Consolas,Monaco,monospace;">{p['marks']} / 100</span>
              </td>
            </tr>
            """
        )

    safe_name = escape(str(row['name']))
    safe_reg = escape(str(row['reg']))
    safe_dept = escape(str(row['department']))
    sem_num = int(row['semester'])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="color-scheme" content="dark" />
  <meta name="supported-color-schemes" content="dark" />
  <title>AcaTier Report Card — {safe_name}</title>
</head>
<body style="margin:0;padding:0;background-color:#060913;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#e2e8f0;">
  <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" bgcolor="#060913" style="background-color:#060913;">
    <tr>
      <td align="center" style="padding:20px 12px;">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="max-width:560px;background-color:#0d1424;border:1px solid #1e293b;border-radius:18px;overflow:hidden;">
          <tr>
            <td align="center" style="padding:28px 24px 22px;background:linear-gradient(180deg,#131e36 0%,#0d1424 100%);border-bottom:1px solid #1e293b;">
              <div style="width:52px;height:52px;line-height:52px;text-align:center;border-radius:14px;background:linear-gradient(135deg,#0f172a 0%,#1e293b 100%);border:1px solid #38bdf8;font-size:26px;margin:0 auto 12px auto;">🎓</div>
              <div style="font-size:23px;font-weight:800;color:#f8fafc;letter-spacing:-0.3px;">AcaTier</div>
              <div style="font-size:11px;font-weight:700;color:#38bdf8;letter-spacing:1.8px;margin-top:4px;text-transform:uppercase;">Academic Performance Report</div>
            </td>
          </tr>
          <tr>
            <td style="padding:24px 20px 24px;">
              <div style="font-size:11px;font-weight:700;color:#94a3b8;letter-spacing:1.2px;text-transform:uppercase;margin-bottom:6px;">Dear Parent,</div>
              <div style="font-size:15px;line-height:1.55;color:#e2e8f0;margin-bottom:8px;">
                Here is the academic performance report for your child <strong style="color:#38bdf8;">{safe_name}</strong>.
              </div>
              <div style="font-size:12px;color:#94a3b8;margin-bottom:20px;">
                Reg: <span style="color:#cbd5e1;font-weight:600;">{safe_reg}</span> &nbsp;&bull;&nbsp;
                <span style="color:#cbd5e1;font-weight:600;">{safe_dept}</span> &nbsp;&bull;&nbsp;
                <span style="color:#cbd5e1;font-weight:600;">Semester {sem_num}</span>
              </div>

              <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-bottom:14px;">
                <tr>
                  <td width="32%" valign="top" style="background-color:#141e33;border:1px solid #1e293b;border-radius:12px;padding:15px 8px;text-align:center;">
                    <div style="font-size:22px;font-weight:800;color:#f8fafc;line-height:1.15;">{total_marks:.1f}</div>
                    <div style="font-size:10px;font-weight:700;color:#94a3b8;letter-spacing:0.9px;text-transform:uppercase;margin-top:6px;">Total / {max_marks}</div>
                  </td>
                  <td width="2%"></td>
                  <td width="32%" valign="top" style="background-color:#141e33;border:1px solid #1e293b;border-radius:12px;padding:15px 8px;text-align:center;">
                    <div style="font-size:22px;font-weight:800;color:{pct_color};line-height:1.15;">{pct:.1f}%</div>
                    <div style="font-size:10px;font-weight:700;color:#94a3b8;letter-spacing:0.9px;text-transform:uppercase;margin-top:6px;">Average</div>
                  </td>
                  <td width="2%"></td>
                  <td width="32%" valign="top" style="background-color:#141e33;border:1px solid #1e293b;border-radius:12px;padding:15px 8px;text-align:center;">
                    <div style="font-size:22px;font-weight:800;color:#a78bfa;line-height:1.15;">#{rank}</div>
                    <div style="font-size:10px;font-weight:700;color:#94a3b8;letter-spacing:0.9px;text-transform:uppercase;margin-top:6px;">Class Rank</div>
                    <div style="font-size:10px;color:#64748b;margin-top:2px;">of {total_students}</div>
                  </td>
                </tr>
              </table>

              <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-bottom:14px;">
                <tr>
                  <td width="32%" style="background-color:#111a2d;border:1px solid #1e293b;border-radius:10px;padding:9px 8px;text-align:center;">
                    <span style="font-size:10px;color:#94a3b8;text-transform:uppercase;letter-spacing:0.7px;">SGPA </span>
                    <strong style="font-size:13px;color:#38bdf8;">{sgpa_val:.2f}</strong>
                  </td>
                  <td width="2%"></td>
                  <td width="32%" style="background-color:#111a2d;border:1px solid #1e293b;border-radius:10px;padding:9px 8px;text-align:center;">
                    <span style="font-size:10px;color:#94a3b8;text-transform:uppercase;letter-spacing:0.7px;">CGPA </span>
                    <strong style="font-size:13px;color:#e2e8f0;">{cumulative:.2f}</strong>
                    <span style="font-size:10px;color:#64748b;">({count}s)</span>
                  </td>
                  <td width="2%"></td>
                  <td width="32%" style="background-color:{status_bg};border:1px solid {status_border};border-radius:10px;padding:9px 8px;text-align:center;">
                    <span style="font-size:11px;font-weight:800;color:{pct_color};letter-spacing:0.9px;">{escape(status)}</span>
                  </td>
                </tr>
              </table>

              <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background-color:#141e33;border:1px solid #1e293b;border-radius:12px;margin-bottom:22px;">
                <tr>
                  <td style="padding:14px 16px;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-bottom:10px;">
                      <tr>
                        <td style="font-size:11px;font-weight:700;color:#94a3b8;letter-spacing:0.9px;text-transform:uppercase;">Overall Performance</td>
                        <td align="right" style="font-size:12px;font-weight:700;color:{tier_color};">{tier_label}</td>
                      </tr>
                    </table>
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background-color:#1e293b;border-radius:999px;overflow:hidden;">
                      <tr>
                        <td width="{bar_width:.1f}%" style="height:8px;background:{bar_gradient};border-radius:999px;font-size:1px;line-height:8px;">&nbsp;</td>
                        <td style="height:8px;font-size:1px;line-height:8px;">&nbsp;</td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>

              <div style="font-size:11px;font-weight:700;color:#94a3b8;letter-spacing:1.3px;text-transform:uppercase;margin-bottom:10px;">Subject-Wise Marks</div>
              <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background-color:#111a2e;border:1px solid #1e293b;border-radius:14px;overflow:hidden;margin-bottom:20px;">
                <tr>
                  <td style="padding:11px 16px;background-color:#152038;border-bottom:1px solid #1e293b;font-size:11px;font-weight:700;color:#94a3b8;letter-spacing:1px;text-transform:uppercase;">Subject</td>
                  <td align="right" style="padding:11px 16px;background-color:#152038;border-bottom:1px solid #1e293b;font-size:11px;font-weight:700;color:#94a3b8;letter-spacing:1px;text-transform:uppercase;">Marks</td>
                </tr>
                {''.join(subject_rows_html)}
              </table>

              <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background-color:#141e33;border:1px solid #1e293b;border-left:3px solid #38bdf8;border-radius:10px;margin-bottom:18px;">
                <tr>
                  <td style="padding:14px 16px;font-size:12px;line-height:1.55;color:#cbd5e1;">
                    We encourage you to discuss these results with your child and reach out to the department advisor for any academic guidance.
                    <div style="font-size:11px;color:#94a3b8;margin-top:6px;">Note: CGPA is provisional if any earlier semester record is missing.</div>
                  </td>
                </tr>
              </table>

              <div style="text-align:center;font-size:11px;color:#64748b;padding-top:4px;">
                Regards, Academic Department &bull; <span style="color:#94a3b8;font-weight:600;">AcaTier</span>
              </div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def connect():
    server = smtplib.SMTP_SSL('smtp.gmail.com', 465, context=ssl.create_default_context(), timeout=20)
    try:
        server.login(st.session_state.get('gmail', '').strip(), st.session_state.get('password', '').replace(' ', ''))
    except Exception:
        server.close()
        raise
    return server


def send(row):
    msg = EmailMessage()
    msg['From'] = st.session_state['gmail'].strip()
    msg['To'] = row['parent']
    msg['Subject'] = report_subject_line(row)
    msg.set_content('Dear Parent,\n\n' + report(row))
    msg.add_alternative(report_html(row), subtype='html')
    with connect() as server:
        server.send_message(msg)
    with sqlite3.connect(DB) as con:
        con.execute('UPDATE results SET sent=1 WHERE reg=? AND semester=?', (row['reg'], int(row['semester'])))


def inject_styles():
    css = "\n".join(
        line.strip()
        for line in """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=Space+Grotesk:wght@600;700&display=swap');
html, body, [class*="css"] {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
}
.stApp {
    background-color: #050811;
    background-image:
        radial-gradient(ellipse 65% 45% at 15% -5%, rgba(56, 189, 248, 0.16), transparent 60%),
        radial-gradient(ellipse 55% 40% at 88% 4%, rgba(139, 92, 246, 0.14), transparent 58%),
        radial-gradient(ellipse 50% 45% at 50% 105%, rgba(16, 185, 129, 0.08), transparent 60%),
        radial-gradient(rgba(148, 163, 184, 0.08) 1px, transparent 1px);
    background-size: 100% 100%, 100% 100%, 100% 100%, 26px 26px;
}
[data-testid="stHeader"] {
    background: rgba(5, 8, 17, 0.65) !important;
    backdrop-filter: blur(14px);
    border-bottom: 1px solid rgba(30, 41, 59, 0.55);
}
[data-testid="stMainBlockContainer"], .block-container {
    padding-top: 1.25rem !important;
    padding-bottom: 3.5rem !important;
    max-width: 1320px !important;
}
/* Hero Showcase */
.acatier-hero {
    position: relative;
    overflow: hidden;
    background: linear-gradient(135deg, rgba(13, 21, 38, 0.94) 0%, rgba(17, 28, 52, 0.92) 55%, rgba(15, 23, 42, 0.96) 100%);
    border: 1px solid rgba(56, 189, 248, 0.28);
    border-radius: 24px;
    padding: 1.75rem 2rem;
    margin-bottom: 1.25rem;
    box-shadow: 0 24px 60px rgba(2, 6, 23, 0.65), inset 0 1px 0 rgba(255, 255, 255, 0.06);
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 1.25rem;
}
.acatier-hero::before {
    content: "";
    position: absolute;
    top: -60px;
    right: -60px;
    width: 240px;
    height: 240px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(56, 189, 248, 0.18) 0%, transparent 70%);
    pointer-events: none;
}
.acatier-brand {
    display: flex;
    align-items: center;
    gap: 1.15rem;
    position: relative;
    z-index: 1;
}
.acatier-logo {
    width: 64px;
    height: 64px;
    border-radius: 18px;
    background: linear-gradient(135deg, rgba(14, 165, 233, 0.24), rgba(99, 102, 241, 0.28));
    border: 1px solid rgba(56, 189, 248, 0.5);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 2rem;
    box-shadow: 0 0 32px rgba(56, 189, 248, 0.25), inset 0 1px 0 rgba(255, 255, 255, 0.14);
}
.acatier-eyebrow {
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: #38bdf8;
    margin-bottom: 0.28rem;
}
.acatier-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #4ade80;
    box-shadow: 0 0 10px #4ade80;
    display: inline-block;
}
.acatier-title {
    font-family: 'Space Grotesk', 'Plus Jakarta Sans', sans-serif;
    font-size: 2.15rem;
    font-weight: 700;
    letter-spacing: -0.03em;
    background: linear-gradient(95deg, #ffffff 0%, #bae6fd 48%, #c4b5fd 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    line-height: 1.08;
}
.acatier-subtitle {
    color: #94a3b8;
    font-size: 0.92rem;
    margin-top: 0.3rem;
}
.acatier-pills {
    display: flex;
    gap: 0.65rem;
    flex-wrap: wrap;
    position: relative;
    z-index: 1;
}
.acatier-pill {
    background: rgba(10, 16, 31, 0.85);
    border: 1px solid rgba(51, 65, 85, 0.75);
    border-radius: 12px;
    padding: 0.52rem 0.95rem;
    font-size: 0.8rem;
    color: #cbd5e1;
    font-weight: 600;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
}
.acatier-pill strong {
    color: #38bdf8;
    font-weight: 700;
}
/* KPI Cards */
.kpi-card {
    background: linear-gradient(180deg, rgba(16, 25, 45, 0.92) 0%, rgba(10, 16, 30, 0.95) 100%);
    border: 1px solid rgba(30, 41, 59, 0.95);
    border-radius: 18px;
    padding: 1.15rem 1.25rem;
    position: relative;
    overflow: hidden;
    box-shadow: 0 12px 30px rgba(2, 6, 23, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.04);
    margin-bottom: 0.65rem;
}
.kpi-accent {
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 3px;
}
.kpi-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 0.55rem;
}
.kpi-label {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    color: #94a3b8;
    font-weight: 700;
}
.kpi-icon-box {
    width: 34px;
    height: 34px;
    border-radius: 10px;
    background: rgba(30, 41, 59, 0.65);
    border: 1px solid rgba(51, 65, 85, 0.6);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.05rem;
}
.kpi-value {
    font-family: 'Space Grotesk', 'Plus Jakarta Sans', sans-serif;
    font-size: 1.85rem;
    font-weight: 700;
    color: #f8fafc;
    line-height: 1.15;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.kpi-sub {
    font-size: 0.78rem;
    color: #64748b;
    margin-top: 0.35rem;
}
/* Segmented Pill Tabs */
div[data-testid="stTabs"] [data-baseweb="tab-list"] {
    gap: 0.45rem;
    background: rgba(11, 18, 34, 0.92);
    border: 1px solid rgba(30, 41, 59, 0.95);
    border-radius: 16px;
    padding: 0.42rem;
    margin-bottom: 1.25rem;
    box-shadow: 0 10px 28px rgba(2, 6, 23, 0.4);
}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"],
div[data-testid="stTabs"] [data-baseweb="tab-border"] {
    display: none !important;
}
div[data-testid="stTabs"] button[role="tab"] {
    border-radius: 11px !important;
    padding: 0.6rem 1.15rem !important;
    color: #94a3b8 !important;
    font-weight: 600 !important;
    border: 1px solid transparent !important;
    transition: all 0.18s ease !important;
    background: transparent !important;
}
div[data-testid="stTabs"] button[role="tab"]:hover {
    color: #f8fafc !important;
    background: rgba(30, 41, 59, 0.55) !important;
}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
    background: linear-gradient(135deg, rgba(14, 165, 233, 0.24), rgba(99, 102, 241, 0.24)) !important;
    color: #ffffff !important;
    border: 1px solid rgba(56, 189, 248, 0.42) !important;
    box-shadow: 0 6px 20px rgba(14, 165, 233, 0.2) !important;
}
/* Section Headers */
.sec-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
    padding-bottom: 0.75rem;
    margin-bottom: 0.95rem;
    border-bottom: 1px solid rgba(30, 41, 59, 0.85);
}
.sec-head-left {
    display: flex;
    align-items: center;
    gap: 0.8rem;
}
.sec-icon {
    width: 40px;
    height: 40px;
    border-radius: 12px;
    background: linear-gradient(135deg, rgba(56, 189, 248, 0.16), rgba(99, 102, 241, 0.18));
    border: 1px solid rgba(56, 189, 248, 0.32);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.15rem;
}
.sec-title {
    font-family: 'Space Grotesk', 'Plus Jakarta Sans', sans-serif;
    font-size: 1.18rem;
    font-weight: 700;
    color: #f8fafc;
    line-height: 1.2;
}
.sec-sub {
    font-size: 0.82rem;
    color: #94a3b8;
    margin-top: 0.12rem;
}
.sec-badge {
    font-size: 0.74rem;
    font-weight: 700;
    padding: 0.3rem 0.75rem;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.12);
    border: 1px solid rgba(56, 189, 248, 0.28);
    color: #7dd3fc;
}
/* Forms, Containers & Inputs */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: rgba(12, 19, 35, 0.72) !important;
    border: 1px solid rgba(30, 41, 59, 0.95) !important;
    border-radius: 18px !important;
    box-shadow: 0 12px 32px rgba(2, 6, 23, 0.35);
}
div[data-testid="stForm"] {
    background: linear-gradient(180deg, rgba(14, 22, 40, 0.86) 0%, rgba(10, 16, 30, 0.9) 100%) !important;
    border: 1px solid rgba(30, 41, 59, 0.95) !important;
    border-radius: 18px !important;
    padding: 1.35rem !important;
    box-shadow: 0 12px 32px rgba(2, 6, 23, 0.4);
}
[data-baseweb="input"] > div,
[data-baseweb="base-input"],
[data-baseweb="select"] > div {
    background-color: #091020 !important;
    border-color: #1e293b !important;
    border-radius: 11px !important;
}
[data-baseweb="input"] > div:focus-within,
[data-baseweb="select"] > div:focus-within {
    border-color: #38bdf8 !important;
    box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.18) !important;
}
/* Buttons */
.stButton > button, .stDownloadButton > button, .stLinkButton > a {
    border-radius: 11px !important;
    font-weight: 600 !important;
    border: 1px solid rgba(51, 65, 85, 0.75) !important;
    transition: transform 0.14s ease, box-shadow 0.14s ease, border-color 0.14s ease !important;
}
.stButton > button:hover, .stDownloadButton > button:hover, .stLinkButton > a:hover {
    border-color: rgba(56, 189, 248, 0.5) !important;
    transform: translateY(-1px);
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
    background: linear-gradient(135deg, #0ea5e9 0%, #6366f1 100%) !important;
    border: none !important;
    color: #ffffff !important;
    box-shadow: 0 8px 22px rgba(14, 165, 233, 0.28) !important;
}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primary"]:hover {
    box-shadow: 0 12px 28px rgba(14, 165, 233, 0.4) !important;
}
/* Podium & Analytics */
.podium-card {
    background: linear-gradient(180deg, rgba(17, 26, 46, 0.96) 0%, rgba(10, 16, 30, 0.96) 100%);
    border-radius: 18px;
    padding: 1.15rem 1.2rem;
    position: relative;
    overflow: hidden;
    box-shadow: 0 14px 34px rgba(2, 6, 23, 0.45);
    margin-bottom: 0.75rem;
}
.podium-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 0.75rem;
}
.podium-medal {
    font-size: 0.78rem;
    font-weight: 800;
    padding: 0.24rem 0.65rem;
    border-radius: 999px;
    letter-spacing: 0.04em;
}
.podium-avatar {
    width: 42px;
    height: 42px;
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: 1.05rem;
    color: #f8fafc;
}
.podium-name {
    font-size: 1.08rem;
    font-weight: 700;
    color: #f8fafc;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.podium-meta {
    font-size: 0.78rem;
    color: #94a3b8;
    margin-top: 0.15rem;
}
.podium-stats {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin-top: 0.85rem;
    padding-top: 0.7rem;
    border-top: 1px solid rgba(30, 41, 59, 0.85);
}
.tier-bar-card {
    background: rgba(13, 21, 38, 0.88);
    border: 1px solid #1e293b;
    border-radius: 16px;
    padding: 0.95rem 1.2rem;
    margin: 0.5rem 0 1rem 0;
}
.tier-track {
    display: flex;
    height: 10px;
    border-radius: 999px;
    overflow: hidden;
    background: #1e293b;
    margin: 0.65rem 0;
}
.tier-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 1rem;
    font-size: 0.78rem;
    color: #cbd5e1;
}
/* Curriculum & Empty Cards */
.curr-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
    gap: 0.75rem;
    margin-bottom: 1rem;
}
.curr-card {
    background: linear-gradient(180deg, rgba(17, 26, 46, 0.92), rgba(11, 18, 34, 0.95));
    border: 1px solid #1e293b;
    border-radius: 14px;
    padding: 0.95rem 1rem;
}
.curr-dept {
    font-weight: 800;
    font-size: 1rem;
    color: #f8fafc;
}
.curr-sem {
    font-size: 0.76rem;
    color: #38bdf8;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
}
.curr-meta {
    margin-top: 0.55rem;
    font-size: 0.8rem;
    color: #94a3b8;
}
.empty-hero {
    background: linear-gradient(135deg, rgba(14, 22, 40, 0.92), rgba(11, 18, 34, 0.96));
    border: 1px dashed rgba(56, 189, 248, 0.35);
    border-radius: 20px;
    padding: 2.2rem 1.5rem;
    text-align: center;
    margin: 0.75rem 0;
}
.empty-icon {
    font-size: 2.5rem;
    margin-bottom: 0.55rem;
}
.empty-title {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.25rem;
    font-weight: 700;
    color: #f8fafc;
}
.empty-sub {
    color: #94a3b8;
    font-size: 0.88rem;
    max-width: 520px;
    margin: 0.35rem auto 1.2rem auto;
}
.empty-steps {
    display: flex;
    justify-content: center;
    flex-wrap: wrap;
    gap: 0.75rem;
}
.empty-step {
    background: rgba(17, 26, 46, 0.85);
    border: 1px solid #1e293b;
    border-radius: 12px;
    padding: 0.55rem 0.95rem;
    font-size: 0.8rem;
    color: #cbd5e1;
}
/* Preview & Snapshot */
.preview-chrome {
    background: linear-gradient(180deg, #161f33 0%, #101727 100%);
    border: 1px solid #1e293b;
    border-bottom: none;
    border-radius: 16px 16px 0 0;
    padding: 0.72rem 1rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    flex-wrap: wrap;
}
.preview-dots {
    display: flex;
    gap: 6px;
    align-items: center;
}
.preview-dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    display: inline-block;
}
.preview-subj {
    font-size: 0.8rem;
    color: #cbd5e1;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.snapshot-box {
    background: rgba(13, 21, 38, 0.95);
    border: 1px solid #1e293b;
    border-radius: 14px;
    padding: 0.95rem 1.05rem;
    margin: 0.6rem 0 1rem 0;
}
.snapshot-row {
    display: flex;
    justify-content: space-between;
    padding: 0.4rem 0;
    border-bottom: 1px solid rgba(30, 41, 59, 0.7);
    font-size: 0.86rem;
}
.snapshot-row:last-child {
    border-bottom: none;
}
.snapshot-k {
    color: #94a3b8;
}
.snapshot-v {
    color: #f1f5f9;
    font-weight: 600;
}
.paper-badge {
    display: inline-block;
    padding: 0.24rem 0.65rem;
    border-radius: 8px;
    background: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.34);
    color: #7dd3fc;
    font-size: 0.78rem;
    font-weight: 700;
    margin-right: 0.45rem;
}
.setup-step {
    display: flex;
    gap: 0.85rem;
    align-items: flex-start;
    padding: 0.7rem 0;
    border-bottom: 1px solid rgba(30, 41, 59, 0.7);
}
.setup-step:last-child {
    border-bottom: none;
}
.setup-num {
    width: 28px;
    height: 28px;
    flex-shrink: 0;
    border-radius: 9px;
    background: linear-gradient(135deg, rgba(14, 165, 233, 0.25), rgba(99, 102, 241, 0.28));
    border: 1px solid rgba(56, 189, 248, 0.4);
    color: #7dd3fc;
    font-weight: 800;
    font-size: 0.8rem;
    display: flex;
    align-items: center;
    justify-content: center;
}
</style>
""".splitlines()
        if line.strip()
    )
    st.markdown(css, unsafe_allow_html=True)


def section_header(title, subtitle, icon, badge=None):
    badge_html = f'<span class="sec-badge">{escape(badge)}</span>' if badge else ''
    st.html(
        f'<div class="sec-head">'
        f'<div class="sec-head-left">'
        f'<div class="sec-icon">{icon}</div>'
        f'<div><div class="sec-title">{escape(title)}</div>'
        f'<div class="sec-sub">{escape(subtitle)}</div></div>'
        f'</div>'
        f'{badge_html}'
        f'</div>'
    )


def render_kpi_card(col, label, value, subtext, icon, accent_css, value_color='#f8fafc'):
    col.html(
        f'<div class="kpi-card">'
        f'<div class="kpi-accent" style="background:{accent_css};"></div>'
        f'<div class="kpi-top"><span class="kpi-label">{escape(label)}</span>'
        f'<span class="kpi-icon-box">{icon}</span></div>'
        f'<div class="kpi-value" style="color:{value_color};">{escape(str(value))}</div>'
        f'<div class="kpi-sub">{escape(subtext)}</div>'
        f'</div>'
    )


def render_podium(view_df):
    top = view_df.head(3).reset_index(drop=True)
    if top.empty:
        return
    medals = [
        ('🥇 #1 Top Rank', 'rgba(250, 204, 21, 0.45)', 'rgba(250, 204, 21, 0.14)', '#fde047', 'linear-gradient(135deg,#eab308,#f59e0b)'),
        ('🥈 #2 Runner-Up', 'rgba(148, 163, 184, 0.42)', 'rgba(148, 163, 184, 0.14)', '#e2e8f0', 'linear-gradient(135deg,#64748b,#94a3b8)'),
        ('🥉 #3 Third Place', 'rgba(251, 146, 60, 0.42)', 'rgba(251, 146, 60, 0.14)', '#fdba74', 'linear-gradient(135deg,#c2410c,#f97316)'),
    ]
    cols = st.columns(len(top))
    for i, r in top.iterrows():
        medal_txt, border_c, pill_bg, pill_fg, avatar_bg = medals[i]
        initials = ''.join(part[0].upper() for part in str(r['name']).split()[:2]) or 'ST'
        pct = float(r['percentage'])
        cols[i].html(
            f'<div class="podium-card" style="border:1px solid {border_c};">'
            f'<div class="podium-head">'
            f'<span class="podium-medal" style="background:{pill_bg};color:{pill_fg};border:1px solid {border_c};">{medal_txt}</span>'
            f'<div class="podium-avatar" style="background:{avatar_bg};">{escape(initials)}</div>'
            f'</div>'
            f'<div class="podium-name">{escape(str(r["name"]))}</div>'
            f'<div class="podium-meta">{escape(str(r["reg"]))} &bull; {escape(str(r["department"]))} &bull; Sem {int(r["semester"])}</div>'
            f'<div class="podium-stats">'
            f'<div><span style="font-size:0.7rem;color:#94a3b8;text-transform:uppercase;">SGPA</span><div style="font-size:1.25rem;font-weight:800;color:#38bdf8;">{float(r["sgpa"]):.2f}</div></div>'
            f'<div style="text-align:right;"><span style="font-size:0.7rem;color:#94a3b8;text-transform:uppercase;">Average</span><div style="font-size:1.25rem;font-weight:800;color:{"#4ade80" if r["status"]=="PASS" else "#f87171"};">{pct:.1f}%</div></div>'
            f'</div>'
            f'</div>'
        )


def render_tier_distribution(view_df):
    total = len(view_df)
    if not total:
        return
    exc = int(((view_df['status'] == 'PASS') & (view_df['percentage'] >= 85)).sum())
    vgood = int(((view_df['status'] == 'PASS') & (view_df['percentage'] >= 75) & (view_df['percentage'] < 85)).sum())
    good = int(((view_df['status'] == 'PASS') & (view_df['percentage'] >= 60) & (view_df['percentage'] < 75)).sum())
    sat = int(((view_df['status'] == 'PASS') & (view_df['percentage'] < 60)).sum())
    attn = int((view_df['status'] == 'FAIL').sum())
    segments = [
        ('Excellent (85%+)', exc, '#22c55e'),
        ('Very Good (75-84%)', vgood, '#38bdf8'),
        ('Good (60-74%)', good, '#6366f1'),
        ('Satisfactory (50-59%)', sat, '#f59e0b'),
        ('Needs Attention', attn, '#ef4444'),
    ]
    bars = ''.join(
        f'<div style="width:{(cnt / total) * 100:.2f}%;background:{color};" title="{label}: {cnt}"></div>'
        for label, cnt, color in segments
        if cnt > 0
    )
    legend = ''.join(
        f'<span><span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:{color};margin-right:5px;"></span>{label}: <strong>{cnt}</strong></span>'
        for label, cnt, color in segments
        if cnt > 0
    )
    st.html(
        f'<div class="tier-bar-card">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;">'
        f'<span style="font-size:0.76rem;font-weight:700;text-transform:uppercase;letter-spacing:0.09em;color:#94a3b8;">Performance Distribution</span>'
        f'<span style="font-size:0.78rem;color:#cbd5e1;"><strong>{total}</strong> record(s)</span>'
        f'</div>'
        f'<div class="tier-track">{bars}</div>'
        f'<div class="tier-legend">{legend}</div>'
        f'</div>'
    )


inject_styles()

df = records()
configs = curricula()

unique_students = int(df['reg'].nunique()) if len(df) else 0
avg_pct = f'{df.percentage.mean():.1f}%' if len(df) else 'N/A'
avg_sgpa_sub = f'Mean SGPA {df.sgpa.mean():.2f}' if len(df) else 'No semester records yet'
top_name = str(df.iloc[0]['name']) if len(df) else 'N/A'
top_sub = f"SGPA {df.iloc[0]['sgpa']:.2f} • {df.iloc[0]['department']}" if len(df) else 'Add results to rank'
sent_count = int(df.sent.sum()) if len(df) else 0
pending_count = int((df.sent == 0).sum()) if len(df) else 0
pass_rate = f'{(df.status == "PASS").mean() * 100:.0f}%' if len(df) else '—'

st.html(
    f'<div class="acatier-hero">'
    f'<div class="acatier-brand">'
    f'<div class="acatier-logo">🎓</div>'
    f'<div>'
    f'<div class="acatier-eyebrow"><span class="acatier-dot"></span> Academic Intelligence Suite</div>'
    f'<div class="acatier-title">AcaTier</div>'
    f'<div class="acatier-subtitle">Student Performance Analytics, Leaderboards &amp; HTML Parent Report Cards</div>'
    f'</div>'
    f'</div>'
    f'<div class="acatier-pills">'
    f'<span class="acatier-pill">📚 <strong>{len(configs)}</strong> Curricula</span>'
    f'<span class="acatier-pill">✅ Pass Rate <strong>{pass_rate}</strong></span>'
    f'<span class="acatier-pill">📨 Pending <strong>{pending_count}</strong></span>'
    f'</div>'
    f'</div>'
)

k1, k2, k3, k4 = st.columns(4)
render_kpi_card(
    k1,
    'Total Students',
    unique_students,
    f'{len(df)} semester record(s)',
    '👩‍🎓',
    'linear-gradient(90deg, #38bdf8, #0284c7)',
)
render_kpi_card(
    k2,
    'Average Score',
    avg_pct,
    avg_sgpa_sub,
    '📊',
    'linear-gradient(90deg, #4ade80, #16a34a)',
    '#4ade80' if len(df) else '#f8fafc',
)
render_kpi_card(
    k3,
    'Top Performer',
    top_name,
    top_sub,
    '🏆',
    'linear-gradient(90deg, #a78bfa, #6366f1)',
    '#c4b5fd' if len(df) else '#f8fafc',
)
render_kpi_card(
    k4,
    'Reports Delivered',
    f'{sent_count} / {len(df)}' if len(df) else '0',
    f'{pending_count} awaiting delivery',
    '✉️',
    'linear-gradient(90deg, #fbbf24, #d97706)',
)

advisor, entry, board, settings = st.tabs(
    ['📚 Class Advisor – Subjects', '➕ Add Student / Semester', '🏅 Leaderboard & Reports', '⚙️ Delivery Settings']
)

with advisor:
    left_cfg, right_cfg = st.columns([1.35, 1], gap='large')
    with left_cfg:
        section_header(
            'Semester & Subject Configuration',
            'Configure paper codes, titles, and credit weights per department and semester.',
            '📐',
            'Advisor Setup',
        )
        c_dept, c_sem, c_cnt = st.columns([2, 1, 1])
        department_input = c_dept.text_input('Department name', key='advisor_department', placeholder='e.g. CSE').strip().upper()
        semester_input = c_sem.number_input('Semester', 1, 12, 1, key='advisor_semester')
        config_key = (department_input, int(semester_input))
        existing = configs.get(config_key, [])
        prefix = f'cfg:{department_input}:{semester_input}:'
        subject_count = c_cnt.selectbox(
            'Papers', list(range(1, 11)), index=len(existing) - 1 if existing else 4, key=prefix + 'count'
        )
        with st.form(prefix + 'form'):
            h1, h2, h3 = st.columns([2, 4, 1.2])
            h1.markdown('**Paper Code**')
            h2.markdown('**Subject Name**')
            h3.markdown('**Credits**')
            subjects = []
            for i in range(subject_count):
                old = existing[i] if i < len(existing) else {}
                a, b, c = st.columns([2, 4, 1.2])
                code = a.text_input(
                    f'Paper {i+1} code',
                    old.get('code', ''),
                    key=prefix + f'code{i}',
                    label_visibility='collapsed',
                    placeholder=f'CS10{i+1}',
                )
                subject = b.text_input(
                    f'Paper {i+1} name',
                    old.get('subject', ''),
                    key=prefix + f'name{i}',
                    label_visibility='collapsed',
                    placeholder=f'Subject {i+1}',
                )
                credits = c.number_input(
                    f'Credits {i+1}',
                    1,
                    10,
                    int(old.get('credits', 3)),
                    key=prefix + f'credit{i}',
                    label_visibility='collapsed',
                )
                subjects.append(dict(code=code.strip().upper(), subject=subject.strip(), credits=int(credits)))
            if st.form_submit_button('Save Semester Configuration', type='primary', use_container_width=True):
                if not department_input or not all(p['code'] and p['subject'] for p in subjects):
                    st.error('Enter the department and every paper code and name.')
                elif len({p['code'] for p in subjects}) != len(subjects):
                    st.error('Paper codes must be unique within a semester.')
                else:
                    with sqlite3.connect(DB) as con:
                        con.execute(
                            'INSERT OR REPLACE INTO curriculum VALUES (?,?,?)',
                            (department_input, int(semester_input), json.dumps(subjects)),
                        )
                    st.session_state['config_notice'] = f'Saved {department_input} — Semester {int(semester_input)} ({len(subjects)} papers).'
                    st.rerun()
        if 'config_notice' in st.session_state:
            st.success(st.session_state.pop('config_notice'))

    with right_cfg:
        section_header(
            'Configured Curricula',
            'Saved department templates ready for marks entry.',
            '🗂️',
            f'{len(configs)} Saved',
        )
        if configs:
            cards_html = ''.join(
                f'<div class="curr-card">'
                f'<div class="curr-sem">Semester {sem}</div>'
                f'<div class="curr-dept">{escape(d)}</div>'
                f'<div class="curr-meta"><strong>{len(ps)}</strong> papers &bull; <strong>{sum(p["credits"] for p in ps)}</strong> credits</div>'
                f'</div>'
                for (d, sem), ps in configs.items()
            )
            st.html(f'<div class="curr-grid">{cards_html}</div>')
            preview_key = st.selectbox(
                'Inspect template papers',
                list(configs.keys()),
                format_func=lambda k: f'{k[0]} — Semester {k[1]}',
            )
            st.dataframe(
                pd.DataFrame(configs[preview_key]).rename(
                    columns={'code': 'Code', 'subject': 'Subject', 'credits': 'Credits'}
                ),
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.html(
                '<div class="empty-hero">'
                '<div class="empty-icon">📚</div>'
                '<div class="empty-title">No Curricula Configured Yet</div>'
                '<div class="empty-sub">Define your department and semester subjects on the left to unlock student marks entry and report cards.</div>'
                '</div>'
            )

with entry:
    section_header(
        'Record Student Marks',
        'Enter marks out of 100 per paper; pass threshold is 50.',
        '✍️',
        'Auto SGPA & CGPA',
    )
    if not configs:
        st.html(
            '<div class="empty-hero">'
            '<div class="empty-icon">🧭</div>'
            '<div class="empty-title">Configure a Semester First</div>'
            '<div class="empty-sub">Head over to the Class Advisor tab to save a department and semester subject template before entering student scores.</div>'
            '</div>'
        )
    else:
        sel1, sel2, sel3 = st.columns([2, 1.2, 2.8])
        department = sel1.selectbox('Department', sorted({d for d, _ in configs}))
        semester = sel2.selectbox('Semester', sorted(sem for d, sem in configs if d == department))
        template = configs[(department, semester)]
        version = hashlib.sha256(json.dumps(template, sort_keys=True).encode()).hexdigest()[:16]
        with sel3:
            st.html(
                f'<div style="margin-top:1.75rem;padding:0.55rem 0.95rem;border-radius:11px;'
                f'background:rgba(56,189,248,0.1);border:1px solid rgba(56,189,248,0.28);'
                f'color:#bae6fd;font-size:0.86rem;font-weight:600;">'
                f'📋 {len(template)} papers &bull; {sum(p["credits"] for p in template)} total credits &bull; Max {100 * len(template)} marks'
                f'</div>'
            )

        with st.form(f'entry:{department}:{semester}:{version}', clear_on_submit=False):
            a, b, c = st.columns([2, 1.5, 2])
            name = a.text_input('Student name', placeholder='e.g. Selvapriya')
            reg = b.text_input('Register number', placeholder='e.g. 22CS001')
            parent = c.text_input('Parent email', placeholder='parent@example.com')

            st.markdown('---')
            mh1, mh2, mh3 = st.columns([4.5, 1.5, 2])
            mh1.markdown('**Subject**')
            mh2.markdown('**Credits**')
            mh3.markdown('**Marks / 100**')

            papers = []
            for i, p in enumerate(template):
                ca, cb, cc = st.columns([4.5, 1.5, 2])
                ca.markdown(
                    f"<span class='paper-badge'>{escape(p['code'])}</span> <strong>{escape(p['subject'])}</strong>",
                    unsafe_allow_html=True,
                )
                cb.markdown(f"<span style='color:#94a3b8;'>{p['credits']} Credits</span>", unsafe_allow_html=True)
                marks = cc.number_input(
                    f'Marks / 100 – Paper {i+1}',
                    0,
                    100,
                    value=None,
                    key=f'mark:{department}:{semester}:{version}:{i}',
                    label_visibility='collapsed',
                    placeholder='0 - 100',
                )
                papers.append(dict(p, marks=marks))

            replace = st.checkbox('Allow updating an existing register number and semester')
            if st.form_submit_button('Calculate & Save Result', type='primary', use_container_width=True):
                if (
                    not all([name.strip(), reg.strip()])
                    or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', parent.strip())
                    or not all(p['marks'] is not None for p in papers)
                ):
                    st.error('Complete all fields and enter a valid parent email.')
                else:
                    percentage, sgpa_val, credits, points, status = calculate(papers)
                    try:
                        with sqlite3.connect(DB) as con:
                            con.execute(
                                ('INSERT OR REPLACE' if replace else 'INSERT')
                                + ' INTO results VALUES (?,?,?,?,?,?,?,?,?,?,?,0)',
                                (
                                    reg.strip(),
                                    semester,
                                    name.strip(),
                                    department,
                                    parent.strip(),
                                    json.dumps(papers),
                                    percentage,
                                    sgpa_val,
                                    credits,
                                    points,
                                    status,
                                ),
                            )
                            # Earlier corrections can change cumulative results in later reports.
                            con.execute(
                                'UPDATE results SET sent=0 WHERE reg=? AND semester>=?', (reg.strip(), semester)
                            )
                        cumulative, count = cgpa(reg.strip(), semester)
                        st.session_state['notice'] = (
                            f'Saved {name.strip()}: {sum(p["marks"] for p in papers)}/{100 * len(papers)} | '
                            f'{percentage:.2f}% | SGPA {sgpa_val:.2f} | CGPA {cumulative:.2f} ({count} recorded semesters) | {status}'
                        )
                        st.rerun()
                    except sqlite3.IntegrityError:
                        st.error('Record already exists. Enable update to replace it.')
        if 'notice' in st.session_state:
            st.success(st.session_state.pop('notice'))

with settings:
    s_left, s_right = st.columns([1.2, 1], gap='large')
    with s_left:
        with st.container(border=True):
            section_header(
                'Gmail Delivery Credentials',
                'Used only in your active browser session; never written to disk.',
                '🔐',
                'SMTP SSL',
            )
            st.text_input('Teacher Gmail address', key='gmail', placeholder='teacher@gmail.com')
            st.text_input('Gmail App Password', type='password', key='password', placeholder='16-character App Password')
            b1, b2 = st.columns(2)
            with b1:
                if st.button('Test email connection', type='primary', use_container_width=True):
                    try:
                        with connect() as server:
                            server.noop()
                        st.success('Gmail authentication successful.')
                    except Exception as e:
                        st.error(f'Connection failed ({type(e).__name__}). Check credentials and network.')
            with b2:
                st.link_button(
                    'Google App Passwords ↗', 'https://myaccount.google.com/apppasswords', use_container_width=True
                )
    with s_right:
        with st.container(border=True):
            section_header(
                'Quick Setup Guide',
                'Connect Gmail in four quick steps.',
                '⚡',
            )
            st.html(
                '<div class="setup-step"><div class="setup-num">1</div><div><strong style="color:#f1f5f9;">Enable 2-Step Verification</strong><div style="font-size:0.82rem;color:#94a3b8;">Turn on 2FA in your Google Account security settings.</div></div></div>'
                '<div class="setup-step"><div class="setup-num">2</div><div><strong style="color:#f1f5f9;">Generate an App Password</strong><div style="font-size:0.82rem;color:#94a3b8;">Open Google App Passwords and create a 16-character password for Mail.</div></div></div>'
                '<div class="setup-step"><div class="setup-num">3</div><div><strong style="color:#f1f5f9;">Verify Connection</strong><div style="font-size:0.82rem;color:#94a3b8;">Paste your Gmail &amp; App Password on the left and click Test email connection.</div></div></div>'
                '<div class="setup-step"><div class="setup-num">4</div><div><strong style="color:#f1f5f9;">Deliver Report Cards</strong><div style="font-size:0.82rem;color:#94a3b8;">Preview the dark-mode HTML report card and dispatch to parents in one click.</div></div></div>'
            )

with board:
    if df.empty:
        st.html(
            '<div class="empty-hero">'
            '<div class="empty-icon">🏆</div>'
            '<div class="empty-title">Your Academic Leaderboard Awaits</div>'
            '<div class="empty-sub">Add your first student record to unlock live class rankings, performance distribution charts, and Gmail-ready HTML report cards.</div>'
            '<div class="empty-steps">'
            '<span class="empty-step">1️⃣ Configure Subjects</span>'
            '<span class="empty-step">2️⃣ Enter Student Marks</span>'
            '<span class="empty-step">3️⃣ Preview &amp; Email Report Cards</span>'
            '</div>'
            '</div>'
        )
    else:
        section_header(
            'Class Leaderboard & Analytics',
            'Filter by department, semester, or search student records in real time.',
            '🏅',
            f'{len(df)} Total Records',
        )
        f1, f2, f3 = st.columns([1.2, 1.2, 2])
        dept_filter = f1.selectbox('Filter department', ['All'] + sorted(df.department.unique().tolist()))
        sem_filter = f2.selectbox('Filter semester', ['All'] + sorted(df.semester.unique().tolist()))
        search_q = f3.text_input('Search student or register no.', placeholder='Type name or register number...').strip().lower()

        view = df.copy()
        if dept_filter != 'All':
            view = view[view.department == dept_filter]
        if sem_filter != 'All':
            view = view[view.semester == sem_filter]
        if search_q:
            view = view[
                view.name.str.lower().str.contains(search_q, na=False)
                | view.reg.str.lower().str.contains(search_q, na=False)
            ]

        if view.empty:
            st.warning('No student records match your current filters.')
        else:
            render_podium(view)
            render_tier_distribution(view)

            display = view[['reg', 'name', 'department', 'semester', 'percentage', 'sgpa', 'status']].copy()
            display.insert(0, 'Rank', [f'#{class_rank(r.reg, r.department, int(r.semester))[0]}' for r in view.itertuples()])
            display['Subjects'] = [len(json.loads(p)) for p in view.papers]
            display['Total marks'] = [
                f"{sum(x['marks'] for x in json.loads(p))}/{100 * len(json.loads(p))}" for p in view.papers
            ]
            display['CGPA'] = [round(cgpa(r.reg, int(r.semester))[0], 2) for r in view.itertuples()]
            display['Delivery'] = ['Sent ✅' if s else 'Pending ⏳' for s in view.sent]
            display.columns = [
                'Class Rank',
                'Register No.',
                'Student Name',
                'Department',
                'Semester',
                'Average %',
                'SGPA',
                'Status',
                'Subjects',
                'Total Marks',
                'CGPA',
                'Email Status',
            ]

            st.dataframe(
                display,
                hide_index=True,
                use_container_width=True,
                column_config={
                    'Average %': st.column_config.ProgressColumn(
                        'Average %', format='%.1f%%', min_value=0, max_value=100
                    ),
                    'SGPA': st.column_config.NumberColumn('SGPA', format='%.2f'),
                    'CGPA': st.column_config.NumberColumn('CGPA', format='%.2f'),
                },
            )

            # Prevent spreadsheet formula injection from user-entered text.
            safe = display.copy()
            for col in ['Register No.', 'Student Name', 'Department']:
                safe[col] = safe[col].map(lambda x: "'" + x if str(x).lstrip().startswith(('=', '+', '-', '@')) else x)

            exp_col1, exp_col2 = st.columns([1, 4])
            exp_col1.download_button(
                'Export CSV', safe.to_csv(index=False), 'results.csv', 'text/csv', use_container_width=True
            )

            st.markdown('<div style="height:1rem;"></div>', unsafe_allow_html=True)
            section_header(
                'Report Card Studio & Parent Delivery',
                'Inspect the exact Gmail HTML report card before downloading or sending.',
                '📨',
                'Live Preview',
            )

            ctrl_col, preview_col = st.columns([1, 1.35], gap='large')
            with ctrl_col:
                with st.container(border=True):
                    idx = st.selectbox(
                        'Select student report',
                        view.index,
                        format_func=lambda i: f"{view.loc[i, 'name']} | {view.loc[i, 'reg']} | Sem {view.loc[i, 'semester']}",
                    )
                    row = view.loc[idx]
                    r_rank, r_total = class_rank(row['reg'], row['department'], int(row['semester']))
                    r_cgpa, r_cnt = cgpa(row['reg'], int(row['semester']))
                    r_papers = json.loads(row['papers'])
                    r_sum = sum(p['marks'] for p in r_papers)
                    r_max = 100 * len(r_papers)
                    delivery_label = 'Sent ✅' if row['sent'] else 'Pending ⏳'

                    st.html(
                        f'<div class="snapshot-box">'
                        f'<div class="snapshot-row"><span class="snapshot-k">Class Rank</span><span class="snapshot-v" style="color:#a78bfa;">#{r_rank} of {r_total}</span></div>'
                        f'<div class="snapshot-row"><span class="snapshot-k">Total Marks</span><span class="snapshot-v">{r_sum} / {r_max} ({row["percentage"]:.1f}%)</span></div>'
                        f'<div class="snapshot-row"><span class="snapshot-k">SGPA / CGPA</span><span class="snapshot-v" style="color:#38bdf8;">{row["sgpa"]:.2f} / {r_cgpa:.2f} ({r_cnt} sem)</span></div>'
                        f'<div class="snapshot-row"><span class="snapshot-k">Result</span><span class="snapshot-v" style="color:{"#4ade80" if row["status"]=="PASS" else "#f87171"};">{escape(row["status"])}</span></div>'
                        f'<div class="snapshot-row"><span class="snapshot-k">Parent Email</span><span class="snapshot-v">{escape(row["parent"])}</span></div>'
                        f'<div class="snapshot-row"><span class="snapshot-k">Delivery Status</span><span class="snapshot-v">{delivery_label}</span></div>'
                        f'</div>'
                    )

                    html_output = report_html(row)
                    safe_file_reg = re.sub(r'[^A-Za-z0-9_-]+', '_', str(row['reg']))
                    st.download_button(
                        'Download HTML Report Card',
                        html_output,
                        file_name=f"report_card_{safe_file_reg}_sem{int(row['semester'])}.html",
                        mime='text/html',
                        use_container_width=True,
                    )

                    confirm = st.checkbox(
                        'I verified parent addresses and am authorized to send these academic records.'
                    )
                    if st.button('Send selected report', disabled=not confirm, use_container_width=True):
                        try:
                            send(row)
                            st.success('HTML report card accepted by Gmail for delivery.')
                        except Exception as e:
                            st.error(f'Sending failed: {type(e).__name__}')

                    pending = view[view.sent == 0]
                    if st.button(
                        f'Send all unsent reports ({len(pending)})',
                        disabled=not confirm or pending.empty,
                        type='primary',
                        use_container_width=True,
                    ):
                        success = 0
                        for _, r in pending.iterrows():
                            try:
                                send(r)
                                success += 1
                            except Exception as e:
                                st.error(f"{r['reg']}: {type(e).__name__}")
                        st.info(f'{success} of {len(pending)} reports accepted by Gmail. Refresh to update delivery counts.')

                    with st.expander('Plain-text fallback view'):
                        txt_output = report(row)
                        st.code(txt_output, language='text')
                        st.download_button(
                            'Download plain text (.txt)',
                            txt_output,
                            file_name=f"report_card_{safe_file_reg}_sem{int(row['semester'])}.txt",
                            use_container_width=True,
                        )

            with preview_col:
                subj_preview = escape(report_subject_line(row))
                st.html(
                    f'<div class="preview-chrome">'
                    f'<div class="preview-dots">'
                    f'<span class="preview-dot" style="background:#ef4444;"></span>'
                    f'<span class="preview-dot" style="background:#f59e0b;"></span>'
                    f'<span class="preview-dot" style="background:#22c55e;"></span>'
                    f'</div>'
                    f'<div class="preview-subj">{subj_preview}</div>'
                    f'</div>'
                )
                preview_height = min(980, max(680, 560 + len(r_papers) * 58))
                components.html(html_output, height=preview_height, scrolling=True)
