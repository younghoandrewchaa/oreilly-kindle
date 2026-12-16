// macOS JavaScript for Automation. Only the functions passed to evaluate run in Chrome.
function prepare(key, count) {
    const inputs = document.querySelectorAll('input[type=file]')
    if (inputs.length !== 1) return 'waiting'
    const input = inputs[0]
    if (input.disabled || input.files.length) return 'waiting'
    if (count > 1 && !input.multiple) throw Error('Choose one export format for this page.')
    window[key] = {input, parts: [], transfer: new DataTransfer()}
    return 'ready'
}

function append(key, chunk, name, type) {
    const state = window[key]
    if (chunk) state.parts.push(Uint8Array.from(atob(chunk), c => c.charCodeAt(0)))
    if (name) {
        state.transfer.items.add(new File(state.parts, name, {type}))
        state.parts = []
    }
    return 'ok'
}

function attach(key) {
    const {input, transfer} = window[key]
    delete window[key]
    if (!input.isConnected || input.files.length) throw Error('Upload form changed.')
    input.files = transfer.files
    input.dispatchEvent(new Event('input', {bubbles: true}))
    input.dispatchEvent(new Event('change', {bubbles: true}))
    return 'ok'
}

function submit(names) {
    const text = document.body.innerText.normalize('NFC')
    if (!names.every(name => text.includes(name.normalize('NFC')))) return 'waiting'
    const buttons = Array.from(document.querySelectorAll('button, input[type=submit], [role=button]'))
        .filter(b => b.getClientRects().length && !b.matches(':disabled, [aria-disabled=true]') &&
            /^send$/i.test((b.innerText || b.value || '').trim()))
    if (buttons.length !== 1) return 'waiting'
    buttons[0].click()
    return 'clicked'
}

function run(paths) {
    ObjC.import('Foundation')
    const chrome = Application('Google Chrome')
    chrome.activate()
    if (!chrome.windows.length) chrome.Window().make()
    const win = chrome.windows[0]
    win.tabs.push(chrome.Tab({url: 'https://www.amazon.co.uk/sendtokindle'}))
    const tab = win.tabs.byId(win.tabs[win.tabs.length - 1].id())
    const key = '__kindle' + $.NSUUID.UUID.UUIDString.js
    function evaluate(fn, args) {
        const code = 'location.origin === "https://www.amazon.co.uk" && /^\\/sendtokindle\\/?$/.test(location.pathname) ? (' +
            fn.toString() + ')(...' + JSON.stringify(args) + ') : "away"'
        return tab.execute({javascript: code})
    }
    function waitFor(fn, args, expected) {
        for (let i = 0; i < 120; i++) {
            if (evaluate(fn, args) === expected) return
            delay(0.5)
        }
        throw Error('Timed out waiting for ' + fn.name)
    }
    waitFor(prepare, [key, paths.length], 'ready')
    const names = []
    for (const path of paths) {
        const name = path.split('/').pop()
        names.push(name)
        const file = $.NSFileHandle.fileHandleForReadingAtPath(path)
        try {
            while (true) {
                const data = file.readDataOfLength(256 * 1024)
                if (!data.length) break
                if (evaluate(append, [key, data.base64EncodedStringWithOptions(0).js]) !== 'ok')
                    throw Error('Upload interrupted.')
            }
        } finally {
            file.closeFile
        }
        const mime = name.endsWith('.pdf') ? 'application/pdf' : 'application/epub+zip'
        if (evaluate(append, [key, '', name, mime]) !== 'ok') throw Error('Upload interrupted.')
    }
    if (evaluate(attach, [key]) !== 'ok') throw Error('Upload interrupted.')
    waitFor(submit, [names], 'clicked')
    return 'clicked'
}
