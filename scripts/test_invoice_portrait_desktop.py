"""Real POS checkout and portrait preview, using the isolated native test runner."""
import base64
import json


def verify_portrait(call, js, click, wait, session, output):
    result = call('POST', f'/session/{session}/execute/async', {
        'script': """
        const done=arguments[arguments.length-1];
        (async()=>{
          const c=await window.__TAURI_INTERNALS__.invoke('get_backend_connection');
          const r=await fetch(c.url+'/products',{method:'POST',headers:{
            'Content-Type':'application/json','X-BillFlow-Desktop':c.token,
            Authorization:'Bearer '+localStorage.getItem('bf_access_token')
          },body:JSON.stringify({name:'Portrait test item',price:200,stock:10})});
          if(!r.ok)throw Error(await r.text());return true;
        })().then(done,e=>done({error:String(e)}));
        """, 'args': [],
    })
    assert result is True, result
    call('POST', f'/session/{session}/url', {'url': 'tauri://localhost/pos'})
    wait(lambda: js('return !!document.querySelector(".product-tile")'), 'POS product missing')
    click('.product-tile')
    click('.pos-cart__footer .btn--lg')
    wait(lambda: js('return !!document.querySelector(".co-actions .btn--primary:not(:disabled)")'), 'Checkout not ready')
    click('.co-actions .btn--primary')
    wait(lambda: js('return !!document.querySelector(".post-sale")'), 'Sale completed preview missing')
    measurements = []
    for width in (1440, 1024):
        call('POST', f'/session/{session}/window/rect', {'width': width, 'height': 900})
        for template in ('studio', 'ledger', 'minimal', 'thermal'):
            click(f'.invoice-print__templates input[value="{template}"]')
            wait(lambda: js(f'return !!document.querySelector("iframe")?.contentDocument?.querySelector(".sheet.{template}") && !document.querySelector(".invoice-print__options .btn").disabled'), 'Preview did not load')
            measured = js("""
              const frame=document.querySelector('iframe'), sheet=frame.contentDocument.querySelector('.sheet');
              const r=sheet.getBoundingClientRect(), f=frame.getBoundingClientRect(), box=frame.parentElement;
              return {width:r.width,height:r.height,frameWidth:f.width,frameHeight:f.height,
                overflow:box.scrollWidth>box.clientWidth,aspect:getComputedStyle(sheet).aspectRatio};
            """)
            assert not measured['overflow'], measured
            assert abs(measured['frameHeight'] - measured['height']) <= 3, measured
            if template == 'thermal':
                assert measured['aspect'] == 'auto', measured
                assert abs(measured['width'] - 80 * 96 / 25.4) < 1, measured
            else:
                assert measured['height'] > measured['width'], measured
                assert abs(measured['height'] / measured['width'] - 297 / 210) < .01, measured
            measurements.append({'window_width': width, 'template': template, **measured})
            if width == 1440 and template == 'studio':
                output.parent.mkdir(parents=True, exist_ok=True)
                output.with_suffix('.png').write_bytes(base64.b64decode(call('GET', f'/session/{session}/screenshot')))
    output.write_text(json.dumps({'native_desktop': True, 'isolated_data': True, 'pos_checkout': True, 'measurements': measurements}, indent=2) + '\n')
    print(output.read_text())
