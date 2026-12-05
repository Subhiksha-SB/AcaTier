import streamlit as st
import sqlite3, json, smtplib, ssl, re
import pandas as pd
from email.message import EmailMessage
from html import escape
from pathlib import Path

st.set_page_config(page_title='AcaTier', page_icon='🎓', layout='wide')
DB = Path(__file__).with_name('acatier.db')
with sqlite3.connect(DB) as con:
    con.execute('''CREATE TABLE IF NOT EXISTS results (reg TEXT, semester INTEGER, name TEXT, department TEXT, parent TEXT, papers TEXT, percentage REAL, sgpa REAL, credits INTEGER, points REAL, status TEXT, sent INTEGER DEFAULT 0, PRIMARY KEY(reg, semester))''')

with sqlite3.connect(DB) as con:
    con.execute("CREATE TABLE IF NOT EXISTS curriculum (department TEXT, semester INTEGER, papers TEXT NOT NULL, PRIMARY KEY(department, semester))")

def curricula():
    with sqlite3.connect(DB) as con:
        return {(d, sem): json.loads(p) for d, sem, p in con.execute('SELECT department, semester, papers FROM curriculum ORDER BY department, semester')}

def grade(mark):
    for minimum, letter, point in [(90,'O',10),(80,'A+',9),(70,'A',8),(60,'B+',7),(50,'B',6)]:
        if mark >= minimum: return letter, point
    return 'F', 0

def calculate(papers):
    if not 1 <= len(papers) <= 10:
        raise ValueError('Select between 1 and 10 subjects.')
    credits = sum(p['credits'] for p in papers)
    points = sum(p['credits'] * grade(p['marks'])[1] for p in papers)
    return sum(p['marks'] for p in papers)/len(papers), points/credits, credits, points, 'PASS' if all(p['marks'] >= 50 for p in papers) else 'FAIL'

def records():
    with sqlite3.connect(DB) as con:
        return pd.read_sql_query('SELECT * FROM results ORDER BY sgpa DESC', con)

def cgpa(reg, semester):
    with sqlite3.connect(DB) as con:
        points, credits, count = con.execute('SELECT SUM(points), SUM(credits), COUNT(*) FROM results WHERE reg=? AND semester<=?', (reg, semester)).fetchone()
    return points/credits, count

def report(row):
    cumulative, count = cgpa(row['reg'], int(row['semester']))
    lines = [f"AcaTier | Academic Performance Report", f"Student: {row['name']}", f"Register number: {row['reg']}", f"Department: {row['department']}", f"Semester: {row['semester']}", '', 'Subject | Marks / 100 | Credits | Grade']
    for p in json.loads(row['papers']):
        lines.append(f"{p.get('code', '')} {p['subject']} | {p['marks']} | {p['credits']} | {grade(p['marks'])[0]}")
    papers = json.loads(row['papers'])
    lines += ['', f"Total: {sum(p['marks'] for p in papers)}/{100 * len(papers)}", f"Percentage: {row['percentage']:.2f}%", f"SGPA: {row['sgpa']:.2f}", f"CGPA: {cumulative:.2f} ({count} recorded semesters)", f"Result: {row['status']}", 'CGPA is provisional if any earlier semester is missing.', 'Regards, Academic Department']
    return '\n'.join(lines)

def connect():
    server = smtplib.SMTP_SSL('smtp.gmail.com', 465, context=ssl.create_default_context(), timeout=20)
    try: server.login(st.session_state.get('gmail','').strip(), st.session_state.get('password','').replace(' ',''))
    except Exception:
        server.close(); raise
    return server

def send(row):
    msg = EmailMessage()
    msg['From'] = st.session_state['gmail'].strip()
    msg['To'] = row['parent']
    msg['Subject'] = f"Academic report - Semester {row['semester']}"
    body = report(row)
    msg.set_content('Dear Parent,\n\n'+body)
    msg.add_attachment(body.encode('utf-8'), maintype='text', subtype='plain', filename='academic_report.txt')
    with connect() as server: server.send_message(msg)
    with sqlite3.connect(DB) as con:
        con.execute('UPDATE results SET sent=1 WHERE reg=? AND semester=?',(row['reg'],int(row['semester'])))

st.title('🎓 AcaTier')
st.caption('Student Performance & Parent Email System')
df = records()
a,b,c,d = st.columns(4)
a.metric('Total students', df['reg'].nunique())
b.metric('Average (all records)', f"{df.percentage.mean():.2f}%" if len(df) else 'N/A')
c.metric('Top performer', df.iloc[0]['name'] if len(df) else 'N/A')
d.metric('Reports sent', int(df.sent.sum()))
advisor, entry, board, settings = st.tabs(['📚 Class Advisor – Subjects','➕ Add student / semester','🏅 Leaderboard & reports','⚙️ Delivery settings'])
configs = curricula()
with advisor:
    st.subheader('Semester & Subject Configuration')
    st.caption('Configure once for each department and semester. Changes apply to future entries; saved reports retain their original subjects.')
    department_input = st.text_input('Department name', key='advisor_department').strip().upper()
    semester_input = st.number_input('Configure semester', 1, 12, 1, key='advisor_semester')
    config_key = (department_input, int(semester_input))
    existing = configs.get(config_key, [])
    prefix = f'cfg:{department_input}:{semester_input}:'
    subject_count = st.selectbox('Number of papers', list(range(1,11)), index=len(existing)-1 if existing else 4, key=prefix+'count')
    with st.form(prefix+'form'):
        subjects = []
        for i in range(subject_count):
            old = existing[i] if i < len(existing) else {}
            a,b,c = st.columns([2,4,1])
            code = a.text_input(f'Paper {i+1} code', old.get('code',''), key=prefix+f'code{i}')
            subject = b.text_input(f'Paper {i+1} name', old.get('subject',''), key=prefix+f'name{i}')
            credits = c.number_input(f'Credits {i+1}', 1, 10, int(old.get('credits',3)), key=prefix+f'credit{i}')
            subjects.append(dict(code=code.strip().upper(), subject=subject.strip(), credits=int(credits)))
        if st.form_submit_button('Save semester configuration', type='primary'):
            if not department_input or not all(p['code'] and p['subject'] for p in subjects):
                st.error('Enter the department and every paper code and name.')
            elif len({p['code'] for p in subjects}) != len(subjects):
                st.error('Paper codes must be unique within a semester.')
            else:
                with sqlite3.connect(DB) as con:
                    con.execute('INSERT OR REPLACE INTO curriculum VALUES (?,?,?)', (department_input, int(semester_input), json.dumps(subjects)))
                st.session_state['config_notice'] = 'Semester configuration saved.'
                st.rerun()
    if 'config_notice' in st.session_state: st.success(st.session_state.pop('config_notice'))
    if configs:
        st.dataframe(pd.DataFrame([{'Department':d,'Semester':sem,'Papers':len(ps),'Credits':sum(p['credits'] for p in ps)} for (d,sem),ps in configs.items()]), hide_index=True)
with entry:
    st.info('Select a configured department and semester. Only its actual papers are counted. Marks are out of 100; pass mark is 50.')
    if not configs:
        st.warning('The class advisor must first save a semester configuration.')
    else:
        department = st.selectbox('Department', sorted({d for d,sem in configs}))
        semester = st.selectbox('Semester', sorted(sem for d,sem in configs if d==department))
        template = configs[(department,semester)]
        import hashlib
        version = hashlib.sha256(json.dumps(template,sort_keys=True).encode()).hexdigest()[:16]
        st.caption(f'{len(template)} papers | {sum(p["credits"] for p in template)} credits')
        with st.form(f'entry:{department}:{semester}:{version}', clear_on_submit=False):
            a,b = st.columns(2)
            name=a.text_input('Student name'); reg=b.text_input('Register number')
            parent=st.text_input('Parent email')
            papers=[]
            for i,p in enumerate(template):
                a,b,c=st.columns([4,2,1])
                a.write(f"{p['code']} – {p['subject']}")
                marks=b.number_input(f'Marks / 100 – Paper {i+1}',0,100,value=None,key=f'mark:{department}:{semester}:{version}:{i}')
                c.write(f"Credits: {p['credits']}")
                papers.append(dict(p,marks=marks))
            replace=st.checkbox('Allow updating an existing register number and semester')
            if st.form_submit_button('Calculate & save result',type='primary'):
                if not all([name.strip(),reg.strip()]) or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',parent.strip()) or not all(p['marks'] is not None for p in papers):
                    st.error('Complete all fields and enter a valid parent email.')
                else:
                    percentage,sgpa,credits,points,status=calculate(papers)
                    try:
                        with sqlite3.connect(DB) as con:
                            con.execute(('INSERT OR REPLACE' if replace else 'INSERT')+' INTO results VALUES (?,?,?,?,?,?,?,?,?,?,?,0)',(reg.strip(),semester,name.strip(),department,parent.strip(),json.dumps(papers),percentage,sgpa,credits,points,status))
                            # Earlier corrections can change cumulative results in later reports.
                            con.execute('UPDATE results SET sent=0 WHERE reg=? AND semester>=?', (reg.strip(),semester))
                        cumulative, count = cgpa(reg.strip(), semester)
                        st.session_state['notice']=f'Saved {name}: {sum(p["marks"] for p in papers)}/{100 * len(papers)} | {percentage:.2f}% | SGPA {sgpa:.2f} | CGPA {cumulative:.2f} ({count} recorded semesters) | {status}'
                        st.rerun()
                    except sqlite3.IntegrityError: st.error('Record already exists. Enable update to replace it.')
        if 'notice' in st.session_state: st.success(st.session_state.pop('notice'))
with settings:
    st.subheader('Gmail delivery settings')
    st.text_input('Teacher Gmail address',key='gmail')
    st.text_input('Gmail App Password',type='password',key='password')
    st.caption('Use a newly generated 16-character App Password. Credentials remain in this session only.')
    st.link_button('Google App Passwords','https://myaccount.google.com/apppasswords')
    if st.button('Test email connection'):
        try:
            with connect() as server: server.noop()
            st.success('Gmail authentication successful.')
        except Exception as e: st.error(f'Connection failed ({type(e).__name__}). Check credentials and network.')
with board:
    if df.empty: st.info('No students yet. Add a student to get started.')
    else:
        sem=st.selectbox('Filter semester',['All']+sorted(df.semester.unique().tolist()))
        view=df if sem=='All' else df[df.semester==sem]
        display=view[['reg','name','department','semester','percentage','sgpa','status','sent']].copy()
        display['Subjects'] = [len(json.loads(p)) for p in view.papers]
        display['Total marks'] = [f"{sum(x['marks'] for x in json.loads(p))}/{100 * len(json.loads(p))}" for p in view.papers]
        display['CGPA']=[round(cgpa(r.reg,int(r.semester))[0],2) for r in view.itertuples()]
        st.dataframe(display,hide_index=True,use_container_width=True)
        # Prevent spreadsheet formula injection from user-entered text.
        safe=display.copy()
        for col in ['reg','name','department']:
            safe[col]=safe[col].map(lambda x: "'"+x if x.lstrip().startswith(('=','+','-','@')) else x)
        st.download_button('Export CSV',safe.to_csv(index=False),'results.csv','text/csv')
        idx=st.selectbox('Select student report',view.index,format_func=lambda i:f"{view.loc[i,'name']} | {view.loc[i,'reg']} | Sem {view.loc[i,'semester']}")
        row=view.loc[idx]
        st.text(report(row))
        st.download_button('Download report',report(row),'academic_report.txt')
        confirm=st.checkbox('I verified parent addresses and am authorized to send these academic records.')
        if st.button('Send selected report',disabled=not confirm):
            try: send(row); st.success('Report accepted by Gmail for delivery.')
            except Exception as e: st.error(f'Sending failed: {type(e).__name__}')
        pending=view[view.sent==0]
        if st.button(f'Send all unsent reports ({len(pending)})',disabled=not confirm or pending.empty,type='primary'):
            success=0
            for _,r in pending.iterrows():
                try: send(r); success+=1
                except Exception as e: st.error(f"{r['reg']}: {type(e).__name__}")
            st.info(f'{success} of {len(pending)} reports accepted by Gmail. Refresh to update delivery counts.')
