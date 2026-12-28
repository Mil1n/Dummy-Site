"""Synthetic Flask and static Control Center browser checks. No external targets."""
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from playwright.sync_api import sync_playwright,expect
ROOT=pathlib.Path(__file__).resolve().parents[1]
PYTHON=os.environ.get('CLOUD_PYTHON',sys.executable)
BASE='http://127.0.0.1:8080/'
STATIC='http://127.0.0.1:8093/'
OP='fixture_operator';USER='fixture_user'
PASSWORD='synthetic-testing-only-123'
NEW_PASSWORD='synthetic-testing-only-456'
NAMES=['metrics','infrastructure','monitor','incidents','account']
def start(args,cwd,env):
    return subprocess.Popen(args,cwd=cwd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def await_url(url,process):
    for _ in range(80):
        if process.poll() is not None:raise AssertionError('Fixture server exited')
        try:
            with urlopen(url,timeout=1) as response:
                if response.status==200:return
        except Exception:time.sleep(.15)
    raise AssertionError('Fixture server unavailable')
def login(page,user,password=PASSWORD):
    page.goto(BASE+'#account')
    form=page.locator('#login')
    expect(form).to_be_visible(timeout=12000)
    form.locator('[name=username]').fill(user)
    form.locator('[name=password]').fill(password)
    form.locator('button[value=login]').click()
    expect(page.locator('#profile')).to_be_visible(timeout=12000)
def tab(page,name):
    page.locator('#cc-tab-'+name).click()
    expect(page.locator('#cc-'+name)).to_be_visible()
def session(context):
    return context.request.get(BASE+'api/session').json()
def api(context,path):
    return context.request.get(BASE+path)
def post(context,path,body,csrf=None):
    if csrf is None: csrf=session(context)['csrf']
    return context.request.post(BASE+path,data=body,headers={'X-CSRF-Token':csrf})
def expect_panel(page,name):
    panel=page.locator('#cc-'+name)
    expect(panel).to_be_visible()
    assert panel.inner_text().strip(),name
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+2'),name
with tempfile.TemporaryDirectory(prefix='milincloud-fixture-') as td:
    root=pathlib.Path(td)
    db=root/'accounts.sqlite3'
    env={**os.environ,'MILIN_DATA':str(root),'MILIN_OPERATOR':OP,'MILIN_SECRET':'synthetic-local-unit-test-key-not-production','MILIN_HTTPS':'0'}
    # Seed OLD schema only. Additive migration is performed by server startup.
    seed='''import sqlite3,sys,json
from werkzeug.security import generate_password_hash
with sqlite3.connect(sys.argv[1]) as c:
 c.execute("CREATE TABLE users(name TEXT PRIMARY KEY,digest TEXT,prefs TEXT)")
 for name in sys.argv[2:4]:
  c.execute("INSERT INTO users VALUES(?,?,?)",(name,generate_password_hash(sys.argv[4]),json.dumps(dict(node=1,lang="ru",light=False))))
'''
    subprocess.run([PYTHON,'-c',seed,str(db),OP,USER,PASSWORD],check=True,cwd=ROOT)
    server=start([PYTHON,'server.py'],ROOT,env)
    static_root=root/'static';static_root.mkdir()
    for name in ('index.html','style.css','script.js','control.html'):
        shutil.copy2(ROOT/name,static_root/name)
    for name in [*ROOT.glob('control-*.mjs'),*ROOT.glob('control-*.css')]:shutil.copy2(name,static_root/name.name)
    shutil.copytree(ROOT/'assets',static_root/'assets')
    static=start([PYTHON,'-m','http.server','8093','--bind','127.0.0.1'],static_root,env)
    try:
        await_url(BASE+'api/lab/status',server);await_url(STATIC,static)
        # One explicit localhost probe into isolated sample database.
        subprocess.run([PYTHON,'control_monitor.py','--once'],check=True,cwd=ROOT,env=env,stdout=subprocess.DEVNULL)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),args=['--no-sandbox'])
            for width in (320,390,1440):
                ctx=browser.new_context(viewport={'width':width,'height':900})
                errors=[];external=[]
                ctx.on('page',lambda p:p.on('pageerror',lambda e:errors.append(str(e))))
                ctx.route('https://**/*',lambda route:(external.append(route.request.url),route.abort()))
                page=ctx.new_page()
                page.on('dialog',lambda dialog:dialog.accept())
                assert api(ctx,'api/control/metrics').status in (401,403)
                login(page,OP)
                assert session(ctx)['operator'] is True
                page.locator('#profile a[href="control.html"]').click()
                expect(page.locator('#cc-user')).to_have_text(OP)
                expect(page.locator('#cc-mode')).to_contain_text('оператора')
                for name in NAMES:
                    tab(page,name);expect_panel(page,name)
                page.locator('#cc-tab-account').press('Home')
                expect(page.locator('#cc-metrics')).to_be_visible()
                expect(page.locator('.metrics-tile strong').first).to_have_text('—')
                page.locator('.metrics-refresh').click()
                expect(page.locator('.metrics-status')).to_contain_text('Снимок обновлён')
                assert page.locator('.metrics-tile strong').first.inner_text()!='—'
                tab(page,'monitor')
                page.get_by_role('button',name='Загрузить записи').click()
                expect(page.locator('.control-monitor-grid')).to_be_visible()
                data=api(ctx,'api/control/monitor?period=1h').json()
                assert data['sampleCount']>=1 and data['successCount']>=1
                tab(page,'infrastructure')
                network=page.locator('#cc-infrastructure')
                network.get_by_role('button',name='Загрузить схему').click()
                expect(network.get_by_role('button',name='Пример схемы')).to_be_enabled()
                network.get_by_role('button',name='Пример схемы').click()
                expect(network.get_by_role('button',name='Сохранить схему')).to_be_enabled()
                network.get_by_role('button',name='Сохранить схему').click()
                expect(network.locator('.infra-status-text')).to_contain_text('Схема сохранена')
                saved=api(ctx,'api/control/infrastructure').json()
                assert saved['revision']>=1 and len(saved['nodes'])>0
                assert post(ctx,'api/control/infrastructure',saved,'bad').status==403
                tab(page,'incidents')
                incident=page.locator('#cc-incidents')
                expect(incident.locator('form button[type=submit]')).to_be_enabled(timeout=12000)
                incident.locator('input[name=title]').fill('Synthetic incident '+str(width))
                incident.get_by_role('button',name='Подставить текущее UTC').first.click()
                incident.locator('form button[type=submit]').click()
                expect(incident).to_contain_text('Synthetic incident '+str(width))
                incident_data=api(ctx,'api/control/incidents').json()
                assert any(x['title']=='Synthetic incident '+str(width) for x in incident_data['incidents'])
                tab(page,'account')
                expect(page.locator('.control-account-session').first).to_be_visible()
                # Clear secrets on leaving tab, without ever submitting them.
                page.locator('#cc-account input[type=password]').first.fill('synthetic unsubmitted')
                tab(page,'metrics')
                expect(page.locator('#cc-account input[type=password]').first).to_have_value('')
                page.locator('#cc-lang').select_option('en')
                expect(page.locator('html')).to_have_attribute('lang','en')
                page.locator('#cc-theme').select_option('light')
                expect(page.locator('html')).to_have_class('light')
                tab(page,'metrics')
                expect_panel(page,'metrics')
                assert not errors,errors
                assert not external,external
                ctx.close()
                print(f'{width}px: existing login, operator gate, metrics, real loopback monitor, map, incidents, sessions, language/theme passed')
            # Ordinary-account isolation and true password change on synthetic account.
            ctx=browser.new_context(viewport={'width':390,'height':844})
            page=ctx.new_page();page.on('dialog',lambda d:d.accept())
            login(page,USER)
            assert session(ctx)['operator'] is False
            assert api(ctx,'api/control/metrics').status==403
            assert api(ctx,'api/control/monitor?period=1h').status==403
            assert api(ctx,'api/control/infrastructure').json()['nodes']==[]
            assert api(ctx,'api/control/incidents').json()['incidents']==[]
            # Second session is revoked by password change.
            second=browser.new_context()
            assert second.request.post(BASE+'api/login',data={'username':USER,'password':PASSWORD}).status==200
            assert session(second)['user']==USER
            page.locator('#profile a[href="control.html"]').click()
            expect(page.locator('#cc-user')).to_have_text(USER)
            tab(page,'account')
            fields=page.locator('#cc-account input[type=password]')
            fields.nth(0).fill(PASSWORD);fields.nth(1).fill(NEW_PASSWORD);fields.nth(2).fill(NEW_PASSWORD)
            page.locator('#cc-account button[type=submit]').click()
            # Wait via API; verify actual token revoked, current remains live.
            for _ in range(60):
                if not session(second)['user']:break
                time.sleep(.15)
            else:raise AssertionError('Old session not revoked')
            assert session(ctx)['user']==USER
            expect(fields.nth(0)).to_have_value('')
            assert second.request.post(BASE+'api/login',data={'username':USER,'password':NEW_PASSWORD}).status==200
            second.close();ctx.close()
            # True static mock: only allowlisted files served, no private data.
            ctx=browser.new_context(viewport={'width':320,'height':844})
            page=ctx.new_page();page.goto(STATIC+'control.html')
            expect(page.locator('#cc-mode')).to_contain_text('Демо')
            for name in NAMES:
                tab(page,name);expect_panel(page,name)
            assert page.locator('#cc-account input[type=password]:visible').count()==0
            ctx.close();browser.close()
            print('Ordinary user isolation, synthetic password change/revocation, static demo passed')
    finally:
        server.terminate();static.terminate()
        server.wait(timeout=10);static.wait(timeout=10)
