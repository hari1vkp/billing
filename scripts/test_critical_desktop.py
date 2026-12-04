"""Real WebKit/Tauri UI acceptance scenario, isolated by test_window_controls.py."""

import json
from pathlib import Path


def verify_critical(call, js, click, wait, session, output):
    def async_js(script):
        result = call(
            "POST",
            f"/session/{session}/execute/async",
            {
                "script": "const done=arguments[arguments.length-1];(async()=>{"
                + script
                + "})().then(done,e=>done({error:String(e)}));",
                "args": [],
            },
        )
        assert not isinstance(result, dict) or "error" not in result, result
        return result

    connection = """
      const c=await window.__TAURI_INTERNALS__.invoke('get_backend_connection');
      async function request(path,body){const r=await fetch(c.url+'/'+path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-BillFlow-Desktop':c.token,Authorization:'Bearer '+localStorage.getItem('bf_access_token')},body:body?JSON.stringify(body):undefined});const data=await r.json();if(!r.ok)throw Error(JSON.stringify(data));return data;}
    """

    def api(script):
        return async_js(connection + script)

    def navigate(path):
        call("POST", f"/session/{session}/url", {"url": "tauri://localhost" + path})

    def button(text):
        assert js(
            'const b=[...document.querySelectorAll("button")].find(x=>x.textContent.trim()==='
            + json.dumps(text)
            + ");if(!b)return false;b.click();return true;"
        ), text

    def field(label, value):
        assert js(
            'const e=[...document.querySelectorAll("label.field")].find(x=>x.querySelector(".field__label")?.textContent.trim()==='
            + json.dumps(label)
            + ')?.querySelector("input");if(!e)return false;Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(e,'
            + json.dumps(value)
            + ');e.dispatchEvent(new Event("input",{bubbles:true}));return true;'
        ), label

    fixture = api("""
      const product=await request('products',{name:'Native return item',price:100,stock:5});
      const sale=await request('pos/checkout',{items:[{product_id:product.id,quantity:2}],method:'cash',checkout_key:crypto.randomUUID()});
      await request('shifts/open',{amount:200});return {product,invoice:sale.invoice};
    """)
    navigate("/admin/billing")
    wait(
        lambda: js('return !!document.querySelector("tr.clickable-row")'),
        "Invoice list did not load",
    )
    js('document.querySelector("tr.clickable-row").click();return true;')
    wait(
        lambda: js(
            'return [...document.querySelectorAll("button")].some(x=>x.textContent.trim()==="Returns / credit notes")'
        ),
        "Returns action missing",
    )
    button("Returns / credit notes")
    field("Native return item · sold 2, returned 0", "1")
    field("Return reason", "Native acceptance return")
    button("Issue credit note")
    wait(
        lambda: (
            len(
                api(
                    "return await request('invoices/"
                    + fixture["invoice"]["id"]
                    + "/credit-notes');"
                )
            )
            == 1
        ),
        "Credit note did not save",
    )
    wait(
        lambda: js(
            'return [...document.querySelectorAll("button")].some(x=>x.textContent.trim()==="Refund / exchange")'
        ),
        "Refund action missing",
    )
    button("Refund / exchange")
    field("Amount", "40")
    button("Record refund")
    wait(
        lambda: api("return (await request('shifts/current')).cash_out===40;"),
        "Refund did not update drawer",
    )
    assert (
        api(
            "return (await request('products/" + fixture["product"]["id"] + "')).stock;"
        )
        == 4
    )
    credit_fixture = api(
        """
      const customer=await request('customers',{name:'Native credit customer',credit_limit:150});
      const sale=await request('pos/checkout',{customer_id:customer.id,items:[{product_id:'"""
        + fixture["product"]["id"]
        + """',quantity:1}],payments:[],allow_credit:true,checkout_key:crypto.randomUUID()});
      const note=await request('invoices/'+sale.invoice.id+'/returns',{request_key:crypto.randomUUID(),reason:'Exchange unpaid goods',items:[{invoice_item_id:sale.invoice.items[0].id,quantity:1,restock:true}]});
      return {customer,invoice:sale.invoice,note};
    """
    )
    navigate("/admin/billing")
    wait(
        lambda: js('return !!document.querySelector("tr.clickable-row")'),
        "Credit invoice did not load",
    )
    js('document.querySelector("tr.clickable-row").click();return true;')
    wait(
        lambda: js(
            'return [...document.querySelectorAll("button")].some(x=>x.textContent.trim()==="Returns / credit notes")'
        ),
        "Credit invoice action missing",
    )
    button("Returns / credit notes")
    wait(
        lambda: js(
            'return [...document.querySelectorAll("button")].some(x=>x.textContent.trim()==="Exchange on customer credit")'
        ),
        "Unpaid exchange action missing",
    )
    button("Exchange on customer credit")
    wait(
        lambda: js(
            'return [...document.querySelectorAll(".modal [role=combobox]")].length===3'
        ),
        "Replacement selector missing",
    )
    js(
        '[...document.querySelectorAll(".modal [role=combobox]")].at(-1).click();return true;'
    )
    wait(
        lambda: js(
            'return [...document.querySelectorAll("[role=option]")].some(x=>x.textContent.trim()==="Native return item")'
        ),
        "Replacement product missing",
    )
    js(
        '[...document.querySelectorAll("[role=option]")].find(x=>x.textContent.trim()==="Native return item").click();return true;'
    )
    wait(
        lambda: js(
            'return [...document.querySelectorAll("button")].some(x=>x.textContent.trim()==="Record exchange"&&!x.disabled)'
        ),
        "Exchange quote missing",
    )
    button("Record exchange")
    wait(
        lambda: api(
            "return (await request('customers/"
            + credit_fixture["customer"]["id"]
            + "/ledger')).outstanding_balance===100;"
        ),
        "Customer-credit exchange did not complete",
    )
    assert (
        api(
            "return (await request('products/" + fixture["product"]["id"] + "')).stock;"
        )
        == 3
    )
    navigate("/admin/settings")
    wait(
        lambda: js(
            'return [...document.querySelectorAll("button")].some(x=>x.textContent.trim()==="Back up now")'
        ),
        "Backup settings missing",
    )
    assert js("""
      const settings = document.querySelector('.settings-page');
      const fields = settings.querySelector('fieldset.settings-fields');
      const restore = settings.querySelector('.settings-manual-backup input[type=file]');
      const normal = getComputedStyle(fields).borderTopWidth === '0px'
        && restore.hidden && settings.scrollWidth <= settings.clientWidth + 1;
      settings.style.maxWidth = '700px';
      const compact = getComputedStyle(settings.querySelector('.settings-backups'))
        .gridTemplateColumns.split(' ').length === 1
        && settings.scrollWidth <= settings.clientWidth + 1;
      settings.style.maxWidth = '';
      return normal && compact;
    """), "Settings layout or backup form styles failed at desktop or compact widths"
    field("Interval in hours", "48")
    button("Save backup settings")
    wait(
        lambda: js('return document.body.textContent.includes("Automatic backup settings saved.")'),
        "Saving the backup schedule did not show confirmation",
    )
    assert api("return (await request('desktop/automatic-backup')).interval_hours;") == 48
    button("Back up now")
    wait(
        lambda: api(
            "return !!(await request('desktop/automatic-backup')).last_success;"
        ),
        "Backup did not complete",
    )
    policy = api("return await request('desktop/automatic-backup');")
    assert Path(policy["last_file"]).is_file() and not policy["last_error"]
    field("Current owner password", "WindowTest@1234")
    button("Generate recovery key")
    try:
        wait(
            lambda: js(
                'return [...document.querySelectorAll("code")].some(x=>x.textContent.length>60)'
            ),
            "Recovery key missing",
        )
    except AssertionError:
        raise AssertionError(
            "Recovery key missing: "
            + js(
                'const a=document.querySelector("[role=alert]");return a?a.textContent:"no error shown";'
            )
        )
    key = js(
        'return [...document.querySelectorAll("code")].find(x=>x.textContent.length>60).textContent;'
    )
    js("localStorage.clear();sessionStorage.clear();return true;")
    navigate("/login")
    wait(
        lambda: js('return !!document.querySelector("input[type=email]")'),
        "Login missing",
    )
    button("Forgot password? Use recovery key")
    field("Owner email", "window@example.com")
    field("Recovery key", key)
    field("New password", "Recovered@1234")
    field("Confirm new password", "Recovered@1234")
    button("Reset password")
    wait(
        lambda: js(
            'return document.body.textContent.includes("Password reset. Sign in with the new password")'
        ),
        "Offline recovery failed",
    )
    click('[aria-label="Close"]')
    for selector, value in [
        ("input[type=email]", "window@example.com"),
        ("input[type=password]", "Recovered@1234"),
    ]:
        js(
            "const e=document.querySelector("
            + json.dumps(selector)
            + ');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(e,'
            + json.dumps(value)
            + ');e.dispatchEvent(new Event("input",{bubbles:true}));return true;'
        )
    click("button[type=submit]")
    wait(
        lambda: js(
            'return location.pathname!=="/login" && !document.querySelector("input[type=email]")'
        ),
        "Sign-in with recovered password failed",
    )
    result = {
        "native_app": True,
        "isolated_data": True,
        "create_return_ui": True,
        "cash_refund_ui_and_stock_ledger": True,
        "unpaid_exchange_ui_customer_credit_and_stock": True,
        "automatic_backup_ui_verified_file": True,
        "recovery_key_ui_and_offline_password_reset_login": True,
    }
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
