"""Native persistence scenario, run by test_window_controls.py --workspace."""
import json


def verify_workspace(call, js, click, wait, session, output):
    def asynchronous(script):
        result = call('POST', f'/session/{session}/execute/async', {
            'script': "const done=arguments[arguments.length-1];(async()=>{" + script + "})().then(done,e=>done({error:String(e)}));",
            'args': [],
        })
        assert not isinstance(result, dict) or 'error' not in result, result
        return result

    connection = """
      const c=await window.__TAURI_INTERNALS__.invoke('get_backend_connection');
      async function request(path,body){
        const response=await fetch(c.url+'/'+path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-BillFlow-Desktop':c.token,Authorization:'Bearer '+localStorage.getItem('bf_access_token')},body:body?JSON.stringify(body):undefined});
        const data=await response.json();if(!response.ok)throw Error(JSON.stringify(data));return data;
      }
    """
    fixture = asynchronous(connection + """
      const user=await request('auth/me');
      const product=await request('products',{name:'Database recovery item',price:25,stock:10});
      const held={id:'legacy-held',label:'Recovery bill',note:'Keep this note',createdAt:new Date().toISOString(),pricingMode:'retail',customer:null,items:[{product,quantity:2,discount_percent:0,unitPrice:25}],invoiceDiscountPct:0,grandTotal:50};
      const key='billflow_held_bills_'+user.business_id;
      await new Promise((resolve,reject)=>{
        const r=indexedDB.open('billflow_pos_locks',1);r.onupgradeneeded=()=>r.result.createObjectStore('heldBills');r.onerror=()=>reject(r.error);
        r.onsuccess=()=>{const db=r.result,tx=db.transaction('heldBills','readwrite');tx.objectStore('heldBills').put({bills:[held],nextWalkIn:2},key);tx.oncomplete=()=>{db.close();resolve();};tx.onabort=()=>reject(tx.error);};
      });
      localStorage.setItem(key,JSON.stringify({bills:[],nextWalkIn:1}));
      localStorage.setItem('billflow.onboarding.v1.'+user.id,JSON.stringify({region:'IN',step:1,finished:true,skipWelcome:true,done:{profile:true},details:{name:'Window test',address:'',industry:'Retail',slug:'window-test',currency:'INR',timeZone:'Asia/Kolkata',language:'en',taxId:''}}));
      localStorage.setItem('billflow.color-theme','dark');localStorage.setItem('billflow.invoice-template','ledger');
      return {user,product};
    """)

    def navigate(path):
        call('POST', f'/session/{session}/url', {'url': 'tauri://localhost' + path})

    def documents():
        return asynchronous(connection + "return await request('workspace-state');")

    def button(text):
        assert js("const b=[...document.querySelectorAll('button')].find(b=>b.textContent.includes(" + json.dumps(text) + "));if(!b)return false;b.click();return true;"), text

    navigate('/pos')
    wait(lambda: js('return !!document.querySelector(".pos-cart__footer")'), 'POS did not open')
    saved = documents()
    assert saved['held-bills']['value']['bills'][0]['id'] == 'legacy-held'
    assert saved['onboarding']['value']['details']['industry'] == 'Retail'
    assert saved['preferences']['value']['billflow.invoice-template'] == 'ledger'
    assert asynchronous("""
      const r=indexedDB.open('billflow_pos_locks',1);
      const empty=await new Promise((resolve,reject)=>{r.onerror=()=>reject(r.error);r.onsuccess=()=>{const db=r.result,tx=db.transaction('heldBills','readonly'),get=tx.objectStore('heldBills').getAll();tx.oncomplete=()=>{db.close();resolve(get.result.length===0);};};});
      return empty && !Object.keys(localStorage).some(k=>k.startsWith('billflow_held_bills_')||k.startsWith('billflow.onboarding.v1.'));
    """) is True
    button('Held Bills')
    wait(lambda: js('return !!document.querySelector(".held-bill")'), 'Imported held bill missing')
    button('Resume')
    wait(lambda: js('return document.querySelector(".pos-cart")?.textContent.includes("Database recovery item")'), 'Resume did not fill cart')
    wait(lambda: js('return [...document.querySelectorAll("[role=status]")].some(e=>e.textContent==="Draft saved")'), 'Resumed draft did not save')
    saved = documents()
    assert saved['held-bills']['value']['bills'] == []
    assert saved['active-cart']['value']['items'][0]['quantity'] == 2
    assert saved['active-cart']['value']['note'] == 'Keep this note'

    assert asynchronous("""
      localStorage.clear();sessionStorage.clear();
      await new Promise((resolve,reject)=>{const r=indexedDB.deleteDatabase('billflow_pos_locks');r.onsuccess=resolve;r.onerror=()=>reject(r.error);r.onblocked=()=>reject(Error('IndexedDB still open'));});
      return true;
    """) is True
    navigate('/login')
    wait(lambda: js('return !!document.querySelector("input[type=email]")'), 'Login missing after browser storage clear')
    for selector, value in [('input[type=email]', 'window@example.com'), ('input[type=password]', 'WindowTest@1234')]:
        js("const e=document.querySelector(" + json.dumps(selector) + ");Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e," + json.dumps(value) + ");e.dispatchEvent(new Event('input',{bubbles:true}));")
    click('button[type=submit]')
    wait(lambda: js('return !document.querySelector("input[type=email]") && location.pathname!=="/login"'), 'Database login failed')
    assert js('return document.documentElement.dataset.theme') == 'dark'
    assert js('return localStorage.getItem("billflow.invoice-template")') == 'ledger'
    navigate('/pos')
    wait(lambda: js('return document.querySelector(".pos-cart")?.textContent.includes("Database recovery item")'), 'Cart lost after browser storage clear')
    wait(lambda: js('return [...document.querySelectorAll("[role=status]")].some(e=>e.textContent==="Draft saved")'), 'Recovered draft did not save')
    assert documents()['onboarding']['value']['done']['profile'] is True
    button('Hold Bill (F4)')
    wait(lambda: js('return !!document.querySelector(".pos-cart__footer") && !document.querySelector(".pos-cart").textContent.includes("Database recovery item")'), 'Cart was not parked')
    saved = documents()
    assert saved['active-cart']['value'] is None
    assert len(saved['held-bills']['value']['bills']) == 1
    assert saved['held-bills']['value']['bills'][0]['items'][0]['product']['id'] == fixture['product']['id']
    evidence = {'native_app': True, 'isolated_data': True, 'indexeddb_preferred_over_stale_localstorage': True, 'legacy_keys_removed_after_commit': True, 'atomic_resume_and_hold': True, 'cart_progress_preferences_survive_complete_browser_storage_clear_and_login': True}
    output.with_suffix('.workspace.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print(json.dumps(evidence))
    navigate('/admin')
    wait(lambda: js('return !!document.querySelector(".topbar .window-controls")'), 'Owner header did not reopen')
