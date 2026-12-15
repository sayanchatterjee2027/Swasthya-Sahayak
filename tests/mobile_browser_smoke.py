"""Optional Playwright mobile smoke test with a local, disposable SQLite server.

Setup: pip install -r requirements.txt playwright
       python -m playwright install chromium
Run:   python tests/mobile_browser_smoke.py
An existing Chromium executable can be supplied with --browser-executable.
No production credentials, external AI calls or patient records are used.
"""
import argparse
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import jwt
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def run_smoke(base, executable, screenshots):
    api = httpx.Client(base_url=base + "/api/v1", trust_env=False)
    def post(path,headers=None,**kwargs):
        r=api.post(path,headers=headers,**kwargs)
        assert r.status_code<300,(path,r.status_code,r.text)
        return r.json()
    def auth(phone,password):
        return {'Authorization':'Bearer '+post('/auth/login',data={'username':phone,'password':password})['access_token']}
    admin=auth('9000000000','AdminPass123')
    # seed dedicated synthetic patients and workers in disposable local database
    worker_phone='9100000001'
    patient_phone='9200000001'
    worker=post('/admin/accounts',admin,json={'full_name':'Test Doctor','phone':worker_phone,'password':'Passw0rd!','role':'healthcare_worker','worker_type':'doctor','facility_name':'Test Clinic','permissions':['view_own_records','edit_own_profile','view_assigned_patients','manage_appointments','use_ai_assistance']})
    patient=post('/admin/accounts',admin,json={'full_name':'Test Patient','phone':patient_phone,'password':'Passw0rd!','role':'patient','worker_id':worker['id'],'preferred_language':'en','permissions':['view_own_records','edit_own_profile','upload_own_documents','use_ai_assistance']})
    ph=auth(patient_phone,'Passw0rd!')
    for i in range(2):post('/prescriptions',ph,json={'doctor_name':'Test Clinician','diagnosis':'Synthetic record '+str(i+1),'items':[{'medicine_name':'Test medicine','dosage':'Recorded dose'}]})
    yesterday=datetime.now(timezone.utc)-timedelta(days=1)
    reminder=post('/reminders',ph,json={'medicine_name':'Synthetic medication','dosage':'Recorded test dose','reminder_time':'08:30','days_of_week':[0,1,2,3,4,5,6],'start_date':yesterday.date().isoformat(),'timezone_name':'Asia/Kolkata'})
    post('/reminders/'+str(reminder['id'])+'/logs',ph,json={'scheduled_for':yesterday.isoformat(),'status':'taken','note':'Synthetic dose log'})
    post('/documents',admin,data={'patient_id':patient['id'],'document_type':'medical_report','description':'Synthetic report for review'},files={'file':('sample-report.pdf',b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF','application/pdf')})
    chat=post('/chat/conversations',ph,json={'language':'en'})
    r=api.patch('/chat/conversations/'+str(chat['id']),headers=ph,json={'title':'Test conversation'})
    assert r.status_code==200,r.text
    print('Fixture accounts, prescriptions and chat created locally',flush=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--disable-dev-shm-usage','--disable-gpu'])
        def login(phone,pwd,width=390):
            ctx=browser.new_context(viewport={'width':width,'height':844},device_scale_factor=1,is_mobile=True,has_touch=True)
            page=ctx.new_page()
            errors=[]
            page.on('pageerror',lambda exc:errors.append(str(exc)))
            page.goto(base+'/app/')
            expect(page.locator('#af input[name=username]')).to_be_visible()
            expect(page.locator('.mobile-welcome-heading')).to_be_visible()
            page.locator('#af input[name=username]').fill(phone)
            page.locator('#af input[name=password]').fill(pwd)
            page.locator('#af button.pri').click()
            expect(page.locator('#app')).to_be_visible(timeout=15000)
            expect(page.locator('#mobile-shortcuts button').first).to_be_visible()
            return ctx,page,errors
        def clickroute(page,route):
            page.locator('#mobile-shortcuts [data-quick="'+route+'"]').click()
            expect(page.locator('#main')).to_have_attribute('data-view',route)
        def back(page,route):
            expect(page.locator('#app-back')).to_be_visible()
            page.locator('#app-back').click()
            expect(page.locator('#main')).to_have_attribute('data-view',route)
        def footer(page,count):
            buttons=page.locator('#mobile-shortcuts button')
            expect(buttons).to_have_count(count)
            for width in [320,360,390,430,700]:
                page.set_viewport_size({'width':width,'height':844})
                boxes=buttons.evaluate_all('els=>els.map(el=>({box:el.getBoundingClientRect().toJSON(),icon:el.querySelector("svg").getBoundingClientRect().toJSON(),label:[...el.querySelectorAll(".quick-label")].find(x=>getComputedStyle(x).display!=="none").getBoundingClientRect().toJSON()}))')
                assert len({round(x['box']['y']) for x in boxes})==1,(width,boxes)
                assert all(x['box']['x']>=-1 and x['box']['right']<=width+1 and x['icon']['width']>=20 and x['label']['height']>0 for x in boxes),(width,boxes)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),('horizontal overflow',width)
                expect(page.locator('#app .top .theme')).to_be_visible()
                assert page.locator('#app .top .theme').bounding_box()['x']+page.locator('#app .top .theme').bounding_box()['width']<=width+1,('theme clipped',width)
            page.set_viewport_size({'width':390,'height':844})
        def check_no_errors(errors):
            assert not errors,errors
        def check_dashboard(page,root,sections,desktop_copy,mobile_copy=None):
            for width in [320,390,430,700]:
                page.set_viewport_size({'width':width,'height':844})
                expect(page.locator(root)).to_be_visible()
                for selector in sections:
                    expect(page.locator(selector).first).to_be_visible()
                expect(page.locator(desktop_copy).first).to_be_hidden()
                if mobile_copy: expect(page.locator(mobile_copy).first).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),('dashboard horizontal overflow',root,width)
            page.set_viewport_size({'width':1280,'height':844})
            expect(page.locator(desktop_copy).first).to_be_visible()
            if mobile_copy: expect(page.locator(mobile_copy).first).to_be_hidden()
            for selector in sections: expect(page.locator(selector).first).to_be_visible()
            page.set_viewport_size({'width':390,'height':844})
            page.evaluate('window.scrollTo(0,0);document.querySelector("#main").scrollTop=0')
        # Verify registration inputs align on a desktop and stack neatly on a phone.
        reg_ctx=browser.new_context(viewport={'width':1280,'height':900})
        reg=reg_ctx.new_page()
        reg.goto(base+'/app/')
        reg.get_by_role('button',name='Create an account').click()
        reg.get_by_role('button',name='Healthcare Worker',exact=True).click()
        reg.locator('#af select[name=worker_type]').select_option('doctor')
        expect(reg.locator('#af input[name=registration_number]')).to_be_visible()
        for width in (1280,1000):
            reg.set_viewport_size({'width':width,'height':900})
            for row in reg.locator('#af .g2').all():
                controls=row.locator('input,select').all()
                a,b=[control.bounding_box() for control in controls]
                assert abs(a['y']-b['y'])<=1,(a,b)
                assert abs(a['height']-b['height'])<=1,(a,b)
        if screenshots:
            reg.locator('#af .sec').screenshot(path=str(screenshots/'registration-alignment.png'))
        reg.set_viewport_size({'width':390,'height':844})
        a=reg.locator('#af select[name=worker_type]').bounding_box()
        b=reg.locator('#af input[name=registration_number]').bounding_box()
        assert abs(a['x']-b['x'])<=1 and b['y']>a['y']+a['height'],(a,b)
        reg_ctx.close()
        print('PASS registration: aligned controls at 1280/1000px and correctly stacked at 390px',flush=True)
        ctx,p,e=login('9000000000','AdminPass123')
        footer(p,6)
        assert p.locator('#mobile-shortcuts button').evaluate_all('els=>els.map(e=>e.dataset.quick)')==['stats','users','appointments','recordsHome','workerRecordsHome','profile']
        check_dashboard(p,'.admin-dashboard',['.ad-kpis','.ad-approvals','.ad-primary .ad-donut','.ad-bars','.ad-pair','.ad-record-grid','.ad-footer','#ad-period','#ad-refresh','#ad-export'],'.ad-heading .dash-desktop-copy','.ad-kpi .dash-mobile-copy')
        expect(p.locator('.ad-kpi')).to_have_count(4)
        expect(p.locator('.ad-panel')).to_have_count(10)
        expect(p.locator('.ad-queue-row')).to_have_count(5)
        period=p.locator('#ad-period')
        period.select_option('7')
        expect(p.locator('#ad-export')).to_be_enabled()
        period.select_option('90')
        expect(p.locator('#ad-export')).to_be_enabled()
        expect(period).to_have_value('90')
        p.locator('[data-review=reset]').tap()
        expect(p.locator('#ad-review')).to_contain_text('No pending Health Worker or Admin reset requests.')
        expect(p.locator('#ad-review .reset-list')).to_be_visible()
        p.locator('[data-review=reset]').tap()
        if screenshots:
            p.evaluate('window.scrollTo(0,0);document.querySelector("#main").scrollTop=0');p.wait_for_timeout(300)
            p.screenshot(path=str(screenshots/'admin-dashboard.png'))
        print('PASS admin mobile dashboard: all sections, period controls, reset queue and full desktop copy',flush=True)
        clickroute(p,'users')
        expect(p.locator('#app-back')).to_be_hidden()
        actions=p.locator('.admin-auth-actions [data-auth-action]')
        expect(actions).to_have_count(3)
        heading=p.locator('.user-auth-heading h2')
        logs=p.locator('.user-auth-heading button')
        for width in [320,390,700,1280]:
            p.set_viewport_size({'width':width,'height':844})
            p.wait_for_timeout(300)
            hb=heading.bounding_box();lb=logs.bounding_box()
            assert hb['x']+hb['width']<=lb['x']+1 and lb['x']+lb['width']<=width+1,(width,hb,lb)
            assert abs(hb['y']+hb['height']/2-lb['y']-lb['height']/2)<=2,(width,hb,lb)
        expect(actions.nth(0)).to_contain_text('Add user')
        expect(actions.nth(1)).to_contain_text('New registration requests')
        expect(actions.nth(2)).to_contain_text('Pending password reset requests')
        for width in [320,390,700]:
            p.set_viewport_size({'width':width,'height':844})
            for idx,key in enumerate(['add','registration','reset']):
                card=actions.nth(idx)
                panel=p.locator('#admin-auth-'+key+'-panel')
                expect(card.locator('.records-home-arrow')).to_have_text('›')
                assert card.evaluate('(el)=>el.nextElementSibling.id')=='admin-auth-'+key+'-panel'
                card.tap()
                expect(card).to_have_attribute('aria-expanded','true')
                expect(panel).to_be_visible()
                expect(p.locator('.admin-auth-panel:not([hidden])')).to_have_count(1)
                p.wait_for_timeout(250)
                cb=card.bounding_box();pb=panel.bounding_box()
                assert abs(pb['y']-(cb['y']+cb['height']))<=12,(width,key,cb,pb)
                assert pb['x']>=0 and pb['x']+pb['width']<=width+1,(width,key,pb)
                assert cb['y']>=0 and cb['y']+cb['height']<=844,(width,key,cb)
                assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),('auth horizontal overflow',width,key)
                if idx==0: expect(p.locator('#account-form')).to_be_visible()
                if idx==1: expect(p.locator('#account-form')).to_be_hidden()
                if screenshots and width==390:
                    p.screenshot(path=str(screenshots/('admin-auth-'+key+'.png')))
            actions.nth(2).tap()
            expect(p.locator('#admin-auth-reset-panel')).to_be_hidden()
            expect(p.locator('.admin-auth-panel:not([hidden])')).to_have_count(0)
        # Desktop geometry: three actions in one row; the active panel spans the grid.
        p.set_viewport_size({'width':1280,'height':844})
        actions.nth(1).tap()
        expect(p.locator('#admin-auth-registration-panel')).to_be_visible()
        p.wait_for_timeout(250)
        boxes=[actions.nth(i).bounding_box() for i in range(3)]
        pb=p.locator('#admin-auth-registration-panel').bounding_box()
        assert len({round(b['y']) for b in boxes})==1,boxes
        assert abs(pb['x']-boxes[0]['x'])<=1 and abs(pb['x']+pb['width']-boxes[2]['x']-boxes[2]['width'])<=1,(boxes,pb)
        actions.nth(1).tap()
        p.set_viewport_size({'width':390,'height':844})
        # Repeat the touch behavior in dark mode, including collapsing the active arrow.
        p.locator('#app .top .theme').tap()
        expect(p.locator('html')).to_have_attribute('data-theme','dark')
        actions.nth(2).tap()
        expect(p.locator('#admin-auth-reset-panel')).to_be_visible()
        actions.nth(2).tap()
        expect(p.locator('#admin-auth-reset-panel')).to_be_hidden()
        p.locator('#app .top .theme').tap()
        if screenshots:
            p.wait_for_timeout(300);p.screenshot(path=str(screenshots/'admin-user-actions.png'))
        print('PASS admin authentication: all three cards respond to touch at 320/390/700px, desktop grid, and dark mode',flush=True)
        p.get_by_role('button',name='Activity logs').click()
        back(p,'users');expect(p.locator('#app-back')).to_be_hidden()
        p.locator('#mobile-menu').click()
        expect(p.locator('#nav button[data-v=systemMonitoring]')).to_be_visible()
        p.locator('#nav button[data-v=systemMonitoring]').click()
        expect(p.locator('#main')).to_have_attribute('data-view','systemMonitoring')
        expect(p.locator('.sm-metric')).to_have_count(4)
        expect(p.locator('.sm-service')).to_have_count(6)
        p.locator('#sm-period').select_option('1')
        expect(p.locator('#sm-refresh')).to_be_enabled()
        expect(p.locator('#sm-period')).to_have_value('1')
        expect(p.locator('#sm-updated')).to_contain_text('Updated')
        assert p.locator('.sm-page').evaluate('el=>el.scrollWidth <= el.clientWidth+1')
        expect(p.locator('#sm-check-ai')).to_be_disabled()
        if screenshots:
            p.screenshot(path=str(screenshots/'system-monitoring.png'))
        print('PASS mobile system monitoring: services, actual API counts, controls and layout',flush=True)
        clickroute(p,'recordsHome')
        expect(p.locator('#main').get_by_text('Users Authentication')).to_have_count(0)
        p.get_by_role('button',name='Patient directory').click()
        expect(p.locator('#patient-directory-list')).to_contain_text('Test Patient')
        p.locator('#patient-directory-list [data-patient-record]').first.click()
        expect(p.locator('#main')).to_have_attribute('data-view','patient')
        back(p,'patientDirectory');back(p,'recordsHome')
        expect(p.locator('#app-back')).to_be_hidden()
        clickroute(p,'workerRecordsHome')
        p.get_by_role('button',name='Worker directory').click()
        back(p,'workerRecordsHome');expect(p.locator('#app-back')).to_be_hidden()
        clickroute(p,'profile')
        expect(p.locator('#main')).to_contain_text('System Admin')
        expect(p.locator('#app-back')).to_be_hidden()
        if screenshots:
            p.wait_for_timeout(350);p.screenshot(path=str(screenshots/'admin.png'))
        check_no_errors(e)
        ctx.close()
        print('PASS admin: 6 footer tabs in one row, account profile, logs and worker records navigation',flush=True)
        ctx,p,e=login(patient_phone,'Passw0rd!')
        footer(p,5)
        check_dashboard(p,'.patient-dash',['.dose-stats','.dose-adherence','.dose-overview-grid .dose-panel','#dose-go-reminders','.dose-history-panel','.dose-filters','#dose-export','.dose-table-wrap','.record-activity-panel','#record-activity-all'],'.patient-dash-head .dash-desktop-copy','.dose-adherence .dash-mobile-copy')
        expect(p.locator('.dose-stats article')).to_have_count(4)
        expect(p.locator('.record-activity-panel')).to_contain_text('sample-report.pdf')
        expect(p.locator('.record-activity-panel')).to_contain_text('Synthetic report for review')
        expect(p.locator('.dose-medicine-list')).to_contain_text('Synthetic medication')
        expect(p.locator('#dose-history-body')).to_contain_text('Synthetic dose log')
        p.locator('#dose-filter-status').select_option('skipped')
        expect(p.locator('#dose-history-body')).to_contain_text('No dose records found.')
        p.locator('#dose-clear-filters').tap()
        expect(p.locator('#dose-history-body')).to_contain_text('Synthetic dose log')
        p.evaluate('window.scrollTo(0,0);document.querySelector("#main").scrollTop=0')
        expect(p.locator('.dose-dashboard-note .dash-mobile-copy')).to_contain_text('Follow your clinician')
        if screenshots:
            p.wait_for_timeout(300);p.screenshot(path=str(screenshots/'patient-dashboard.png'))
        print('PASS patient mobile dashboard: metrics, medication schedule, dose history, filters and medical caution retained',flush=True)
        clickroute(p,'appointments')
        expect(p.locator('#app-back')).to_be_hidden()
        clickroute(p,'recordsHome')
        p.get_by_role('button',name='Prescriptions',exact=False).click()
        expect(p.locator('#rx-switcher')).to_be_visible()
        assert p.locator('#rx-switcher').bounding_box()['width']>=300
        assert p.locator('.rx-heading-row').bounding_box()['y']<p.locator('#rx-search').bounding_box()['y']
        expect(p.get_by_role('button',name='List view')).to_have_count(0)
        p.locator('#rx-switcher').select_option(label=p.locator('#rx-switcher option').filter(has_text='Synthetic record 2').inner_text())
        expect(p.locator('#rx-source')).to_be_visible()
        p.locator('#rx-switcher').select_option(label=p.locator('#rx-switcher option').filter(has_text='Synthetic record 1').inner_text())
        expect(p.locator('#rx-source-text')).to_contain_text('Synthetic record 1')
        p.locator('#rx-switcher').select_option('')
        expect(p.locator('#rx-search')).to_be_visible()
        p.locator('#app .top .theme').click()
        expect(p.locator('html')).to_have_attribute('data-theme','dark')
        p.get_by_text('Add / upload prescription',exact=True).click()
        expect(p.locator('#rx-ocr')).to_be_visible()
        summary_bg=p.locator('.rx-page details.add summary').evaluate('el=>getComputedStyle(el).backgroundImage')
        assert '255, 255, 255' not in summary_bg,summary_bg
        if screenshots:
            p.wait_for_timeout(350);p.screenshot(path=str(screenshots/'rx-dark.png'),full_page=True)
        back(p,'recordsHome');expect(p.locator('#app-back')).to_be_hidden()
        p.get_by_role('button',name='Discharge summaries').click()
        expect(p.locator('details.record-add summary')).to_have_text('Add / upload discharge summary')
        back(p,'recordsHome')
        clickroute(p,'dashboard')
        # real touch gestures via Chrome DevTools Protocol
        cdp=ctx.new_cdp_session(p)
        def swipe(x1,y1,x2,y2):
            cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x1,'y':y1}]})
            for i in range(1,6):cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x1+(x2-x1)*i/5,'y':y1+(y2-y1)*i/5}]})
            cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
        swipe(5,180,6,320)
        expect(p.locator('#mobile-menu')).to_have_attribute('aria-expanded','false')
        swipe(5,180,135,184)
        expect(p.locator('#mobile-menu')).to_have_attribute('aria-expanded','true')
        p.locator('#nav [data-v=sahajjo]').click()
        expect(p.locator('#main')).to_have_attribute('data-view','sahajjo')
        history=p.locator('#sahajjo-history-toggle')
        portal_header=p.locator('#app .top')
        expect(portal_header).to_be_visible()
        expect(portal_header.locator('.theme')).to_be_visible()
        expect(portal_header.locator('#mobile-menu')).to_be_visible()
        portal_header.locator('#mobile-menu').click()
        expect(p.locator('#portal-sidebar')).to_be_visible()
        p.locator('#dots').click()
        expect(portal_header.locator('#mobile-menu')).to_have_attribute('aria-expanded','false')
        expect(history).to_be_visible()
        assert history.bounding_box()['x']<40
        assert history.bounding_box()['y']>=portal_header.bounding_box()['y']+portal_header.bounding_box()['height']-1
        expect(history).to_have_attribute('aria-label','Open chat history')
        history.click()
        expect(history).to_have_attribute('aria-label','Close chat history')
        drawer=p.locator('#sahajjo-page-history')
        expect(drawer).to_be_visible()
        expect(drawer).to_contain_text('Test conversation')
        p.wait_for_timeout(300)
        assert drawer.bounding_box()['width']<390
        search=p.locator('#sahajjo-page-history #sahajjo-search')
        assert search.bounding_box()['height']<=37, search.evaluate("e=>({box:e.getBoundingClientRect().toJSON(),height:getComputedStyle(e).height,minHeight:getComputedStyle(e).minHeight,flex:getComputedStyle(e).flex,boxSizing:getComputedStyle(e).boxSizing,padding:getComputedStyle(e).padding})")
        expect(p.locator('#main .sahajjo-workspace')).to_be_visible()
        assert search.evaluate('e=>{const b=e.getBoundingClientRect();return document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)===e}')
        search.click()
        search.fill('Test')
        expect(drawer).to_contain_text('Test conversation')
        search.fill('')
        search.blur()
        p.locator('#sahajjo-page-history-shade').click(position={'x':380,'y':50})
        expect(drawer).to_be_hidden()
        history.click()
        expect(drawer).to_be_visible()
        p.wait_for_timeout(300)
        if screenshots:p.screenshot(path=str(screenshots/'chat-history.png'))
        history.click()
        expect(drawer).to_be_hidden()
        history.click()
        expect(drawer).to_be_visible()
        p.locator('#sahajjo-page-history [data-open]').first.click()
        expect(drawer).to_be_hidden()
        p.locator('#sahajjo-page-back').click()
        expect(p.locator('#main')).to_have_attribute('data-view','dashboard')
        p.locator('#sahajjo-launcher').click()
        expect(p.locator('#sahajjo-popup-history-toggle')).to_be_visible()
        p.locator('#sahajjo-popup-history-toggle').click()
        expect(p.locator('#sahajjo-popup-history')).to_contain_text('Test conversation')
        p.wait_for_timeout(300)
        popup_search=p.locator('#sahajjo-popup-history #sahajjo-search')
        assert popup_search.bounding_box()['height']<=37
        assert popup_search.evaluate('e=>{const b=e.getBoundingClientRect();return document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)===e}')
        assert p.locator('#sahajjo-popup-history').bounding_box()['width']<390
        p.locator('#sahajjo-popup-history-toggle').click()
        expect(p.locator('#sahajjo-popup-history')).to_be_hidden()
        p.locator('#sahajjo-panel-close').click()
        expect(p.locator('#sahajjo-panel')).to_be_hidden()
        check_no_errors(e)
        ctx.close()
        print('PASS patient: Back, prescription switching, dark mode, discharge, swipe, menu and bubble chat history',flush=True)
        ctx,p,e=login(worker_phone,'Passw0rd!')
        footer(p,5)
        check_dashboard(p,'.staff-overview',['.overview-metrics','.overview-panels .overview-panel','.overview-recent','.overview-patient-row','.overview-patient-condition','#overview-refresh','#overview-patients'],'.staff-overview-head p.dash-desktop-copy','.overview-panels .dash-mobile-copy')
        expect(p.locator('.overview-metric')).to_have_count(4)
        if screenshots:
            p.wait_for_timeout(300);p.screenshot(path=str(screenshots/'worker-dashboard.png'))
        p.locator('#app .top .theme').tap()
        expect(p.locator('html')).to_have_attribute('data-theme','dark')
        expect(p.locator('.overview-patient-condition').first).to_be_visible()
        if screenshots:
            p.wait_for_timeout(300);p.screenshot(path=str(screenshots/'worker-dashboard-dark.png'))
        p.locator('#app .top .theme').tap()
        print('PASS worker mobile dashboard: metrics, condition and completeness charts, patient list and dark mode',flush=True)
        clickroute(p,'profile')
        expect(p.locator('#main')).to_contain_text('Test Doctor')
        expect(p.locator('#app-back')).to_be_hidden()
        check_no_errors(e);ctx.close()
        # Close the browser context completely; reload only its persistent cookie
        # and non-secret preferences (no sessionStorage/access token).
        ctx,p,e=login(patient_phone,'Passw0rd!')
        cookies=ctx.cookies()
        remembered=next(c for c in cookies if c['name']=='swasthya_session')
        assert remembered['httpOnly'] and remembered['sameSite']=='Strict'
        assert remembered['expires']-time.time()>2*86400
        assert p.evaluate("sessionStorage.getItem('t')===null")
        assert p.evaluate("Object.keys(localStorage).every(k=>!String(localStorage.getItem(k)).includes(tok))")
        saved=ctx.storage_state();ctx.close()
        ctx=browser.new_context(viewport={'width':390,'height':844},device_scale_factor=1,is_mobile=True,has_touch=True,storage_state=saved)
        p=ctx.new_page()
        p.goto(base+'/app/')
        expect(p.locator('#app')).to_be_visible(timeout=15000)
        expect(p.locator('#who')).to_contain_text('Test Patient')
        expect(p.locator('#auth')).to_be_hidden()
        old=p.evaluate('tok')
        claims=jwt.decode(old,options={'verify_signature':False})
        claims['exp']=int(time.time())-60
        expired=jwt.encode(claims,'local-browser-test-key-not-for-production',algorithm='HS256')
        p.evaluate('(expired)=>{tok=expired}',expired)
        p.locator('#dose-refresh').tap()
        expect(p.locator('.dose-stats')).to_be_visible(timeout=15000)
        p.wait_for_function('(expired)=>tok!==expired && Boolean(tok)',arg=expired)
        expect(p.locator('#auth')).to_be_hidden()
        # Network loss during logout must not reopen the account. The next
        # online launch finishes the server-side logout before sign-in.
        p.route('**/api/v1/auth/logout',lambda route:route.abort())
        p.locator('#mobile-menu').tap()
        p.locator('#out').tap()
        expect(p.locator('#auth')).to_be_visible()
        expect(p.locator('#app')).to_be_hidden()
        p.wait_for_function("localStorage.getItem('swasthya_pending_logout')==='1'")
        p.unroute('**/api/v1/auth/logout')
        p.reload()
        p.wait_for_function("localStorage.getItem('swasthya_pending_logout')===null")
        expect(p.locator('#auth')).to_be_visible()
        expect(p.locator('#app')).to_be_hidden()
        assert not any(c['name']=='swasthya_session' for c in ctx.cookies())
        p.reload()
        expect(p.locator('#af input[name=username]')).to_be_visible()
        expect(p.locator('#app')).to_be_hidden()
        ctx.close();browser.close()
        print('PASS persistent mobile session: browser restart, expired access-token renewal, offline logout and no automatic re-login',flush=True)
        print('PASS healthcare worker: 5 tabs, profile and root Back behavior',flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-executable")
    parser.add_argument("--screenshots", type=Path, help="Optional output directory for synthetic-data screenshots")
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="swasthya-browser-") as tmp:
        temp = Path(tmp)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = {**os.environ,
               "DATABASE_URL": "sqlite:///" + str(temp / "browser.db"),
               "UPLOAD_DIR": str(temp / "uploads"),
               "SECRET_KEY": "local-browser-test-key-not-for-production",
               "FIRST_ADMIN_PHONE": "9000000000",
               "FIRST_ADMIN_PASSWORD": "AdminPass123",
               "FIRST_ADMIN_EMAIL": "admin@example.com",
               "FIRST_ADMIN_NAME": "System Admin",
               "AI_PROVIDER": "demo",
               "OPENAI_API_KEY": "",
               "INDIC_SPEAK_URL": "",
               "TWILIO_ACCOUNT_SID": "",
               "TWILIO_AUTH_TOKEN": "",
               "TWILIO_FROM_NUMBER": "",
               "VAPID_PUBLIC_KEY": "",
               "VAPID_PRIVATE_KEY": ""}
        base = f"http://127.0.0.1:{port}"
        with (temp / "server.log").open("w+") as log:
            server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
                                       "--host", "127.0.0.1", "--port", str(port)],
                                      cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    if server.poll() is not None:
                        log.seek(0)
                        raise RuntimeError("Test server exited: " + log.read())
                    try:
                        if httpx.get(base + "/app/", trust_env=False, timeout=1).status_code == 200:
                            break
                    except httpx.RequestError:
                        pass
                    time.sleep(.2)
                else:
                    raise RuntimeError("Test server did not become ready")
                run_smoke(base, args.browser_executable, args.screenshots)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    main()
