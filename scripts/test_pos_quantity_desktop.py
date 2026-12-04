"""Quantity editing in the real POS, using the isolated native test runner."""
import json


def verify_quantity(call, js, click, wait, session, output):
    def api(script):
        result = call('POST', f'/session/{session}/execute/async', {
            'script': """
            const done=arguments[arguments.length-1];
            (async()=>{
              const c=await window.__TAURI_INTERNALS__.invoke('get_backend_connection');
              async function request(path,body){
                const r=await fetch(c.url+'/'+path,{method:body?'POST':'GET',headers:{
                  'Content-Type':'application/json','X-BillFlow-Desktop':c.token,
                  Authorization:'Bearer '+localStorage.getItem('bf_access_token')
                },body:body?JSON.stringify(body):undefined});
                if(!r.ok)throw Error(await r.text());return r.json();
              }
            """ + script + "})().then(done,e=>done({error:String(e)}));",
            'args': [],
        })
        assert not isinstance(result, dict) or 'error' not in result, result
        return result

    def edit(value):
        assert js("""
          const input=document.querySelector('.qty-stepper input');
          if(!input)return false;input.focus();
          Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,
        """ + json.dumps(value) + ");input.dispatchEvent(new Event('input',{bubbles:true}));return true;")

    def quantity():
        return js("return document.querySelector('.qty-stepper input')?.value;")

    def saved_quantity():
        return api("return (await request('workspace-state'))['active-cart'].value?.items[0]?.quantity ?? null;")

    api("return request('products',{name:'Quantity test item',price:25,stock:20});")
    call('POST', f'/session/{session}/url', {'url': 'tauri://localhost/pos'})
    wait(lambda: js("return !!document.querySelector('.product-tile');"), 'POS product missing')
    click('.product-tile')
    wait(lambda: saved_quantity() == 1, 'Initial cart did not save')

    edit('')
    assert js("return document.querySelectorAll('.cart-row').length===1;"), 'Clearing quantity removed the cart item'
    assert quantity() == '', 'Quantity cannot be cleared for replacement'
    assert saved_quantity() == 1, 'Empty input changed the saved bill'
    edit('5')
    wait(lambda: quantity() == '5' and saved_quantity() == 5, 'Replacement quantity did not save')
    assert js("return document.querySelector('.cart-row__total').textContent.includes('125.00');"), 'Line total did not update'

    click('[aria-label="Increase quantity"]')
    wait(lambda: quantity() == '6', 'Increase button did not update the input')
    click('[aria-label="Decrease quantity"]')
    wait(lambda: quantity() == '5' and saved_quantity() == 5, 'Decrease button did not update the saved bill')
    for invalid in ('', '0', '-2', '1.5'):
        edit(invalid)
        assert saved_quantity() == 5, 'Invalid input changed the saved bill'
        click('.cart-row__name')
        wait(lambda: quantity() == '5', 'Invalid input did not restore the last valid quantity')

    call('POST', f'/session/{session}/refresh', {})
    wait(lambda: quantity() == '5', 'Quantity did not survive reopening POS')
    edit('1')
    wait(lambda: saved_quantity() == 1, 'Quantity of one did not save')
    click('[aria-label="Decrease quantity"]')
    wait(lambda: js("return document.querySelectorAll('.cart-row').length===0;"), 'Intentional removal no longer works')
    wait(lambda: saved_quantity() is None, 'Removed item remains in the saved bill')
    evidence = {'native_desktop': True, 'isolated_data': True, 'clear_and_replace': 'passed',
                'totals_and_saved_cart': 'passed', 'stepper_buttons': 'passed',
                'invalid_input_restores_last_quantity': 'passed', 'reload_persistence': 'passed',
                'intentional_removal': 'passed'}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(evidence, indent=2) + '\n')
    print(output.read_text())
