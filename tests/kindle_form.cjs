// Run with node tests/kindle_form.cjs. No Chrome session or network required.
const assert = require('node:assert/strict')
const vm = require('node:vm')
const fs = require('node:fs')
const input = {files: [], isConnected: true, multiple: true, dispatchEvent() {}}
let clicks = 0
const button = {innerText: 'Send', getClientRects: () => [1], matches: () => false,
    click: () => clicks++}
let buttons = [button]
const document = {body: {innerText: ''}, querySelectorAll: s => s.startsWith('input') ? [input] : buttons}
class DataTransfer {
    files = []
    items = {add: f => this.files.push(f)}
}
const page = {document, window: {}, File, Event, DataTransfer, atob}
vm.runInNewContext(fs.readFileSync('src/oreilly_kindle/kindle.js', 'utf8'), page)
assert.equal(page.prepare('test', 2), 'ready')
const names = ['책.epub', '책.pdf']
for (const name of names) {
    page.append('test', 'YWJj')
    page.append('test', '', name, 'application/octet-stream')
}
page.attach('test')
assert.deepEqual(input.files.map(f => [f.name, f.size]), names.map(n => [n, 3]))
document.body.innerText = names[0]
assert.equal(page.submit(names), 'waiting')
document.body.innerText = names.join('\n')
buttons = [button, button]
assert.equal(page.submit(names), 'waiting')
assert.equal(clicks, 0)
buttons = [button]
assert.equal(page.submit(names), 'clicked')
assert.equal(clicks, 1)
