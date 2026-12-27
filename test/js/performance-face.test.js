// SPDX-FileCopyrightText: 2026 MOD Audio UG
// SPDX-License-Identifier: AGPL-3.0-or-later

const { test } = require('node:test')
const assert = require('node:assert/strict')
const { makeWindow } = require('./harness.js')

const control = (symbol, widget, inner) =>
    `<div mod-role="input-control-port" mod-port-symbol="${symbol}" mod-widget="${widget}"` +
    ` mod-widget-rotation="270">${inner || ''}</div>`

const FACE = '<div>' +
    control('gain', 'film') +
    '<span mod-role="input-control-value" mod-port-symbol="gain"></span>' +
    control('sw', 'switch') +
    control('mode', 'custom-select',
        '<div mod-role="enumeration-option" mod-port-value="0">A</div>' +
        '<div mod-role="enumeration-option" mod-port-value="1">B</div>') +
    '<div mod-role="input-parameter" mod-parameter-uri="urn:p" mod-widget="film" mod-widget-rotation="270"></div>' +
    '<div mod-role="bypass"></div><div mod-role="bypass-light"></div></div>'

const port = (symbol, properties, scalePoints) => ({
    symbol, name: symbol, index: 0, properties, scalePoints: scalePoints || [], units: {},
    ranges: { minimum: 0, maximum: 1, default: 0 }, comment: '', designation: '',
})

// A plugin on the board, bypassed when loaded, its performance face not yet built
function plugin() {
    const ctx = makeWindow({ url: 'http://localhost:8888/' })
    ctx.$.fn.resize = function () { return this }
    ctx.load('js/modgui.js')

    const effect = {
        uri: 'urn:x', name: 'x', presets: [],
        parameters: [{
            uri: 'urn:p', label: 'p', type: 'http://lv2plug.in/ns/ext/atom#Float',
            ranges: { minimum: 0, maximum: 1, default: 0 }, units: {},
        }],
        gui: { iconTemplate: FACE, settingsTemplate: FACE },
        ports: { control: { input: [
            port('gain', []),
            port('sw', ['toggled', 'integer']),
            port('mode', ['enumeration', 'integer'], [{ value: 0, label: 'A' }, { value: 1, label: 'B' }]),
        ], output: [] } },
    }
    const sent = []
    const gui = new ctx.window.GUI(effect, {
        bypassed: true, loadDependencies: false,
        change: (p, value) => sent.push([p, value]), patchSet: (...a) => sent.push(a),
    })
    gui.render('/graph/x', () => {})
    return { gui, sent }
}

const film = (face, symbol) => face.find(`[mod-port-symbol=${symbol}][mod-widget]`)

function shown(face) {
    return {
        gain: film(face, 'gain')[0].style.transform,
        label: face.find('span').text(),
        sw: film(face, 'sw').hasClass('on'),
        mode: face.find('.selected').text(),
        parameter: face.find('[mod-role=input-parameter]')[0].style.transform,
        bypassed: face.find('[mod-role=bypass]').hasClass('on'),
        light: face.find('[mod-role=bypass-light]').hasClass('on'),
    }
}

test('the face starts on the current values, not the defaults', () => {
    const { gui, sent } = plugin()
    gui.setPortWidgetsValue('gain', 0.8, null, true)
    gui.setPortWidgetsValue('sw', 1, null, true)
    gui.setPortWidgetsValue('mode', 1, null, true)
    gui.setWritableParameterValue('urn:p', 'f', '0.8', null, true)

    const face = shown(gui.performanceIcon())
    assert.deepEqual(face, shown(gui.icon))
    assert.deepEqual(face, {
        gain: 'rotate(81deg)', label: '0.80', sw: true, mode: 'B',
        parameter: 'rotate(81deg)', bypassed: true, light: false,
    })
    assert.deepEqual(sent, [], 'showing the face must not send anything to the host')
})

test('a bypass changed by the host survives building the face', () => {
    const { gui } = plugin()
    gui.setPortWidgetsValue(':bypass', 0, null, true)

    const face = shown(gui.performanceIcon())
    assert.equal(face.bypassed, false)
    assert.equal(face.light, true)
    assert.equal(shown(gui.icon).bypassed, false, 'the board keeps the live value')
    assert.equal(gui.controls[':bypass'].value, 0)
})

test('a control disabled by its addressing is disabled on the face', () => {
    const { gui } = plugin()
    gui.disable('gain')

    const face = gui.performanceIcon()
    assert.equal(film(face, 'gain').data('enabled'), false)
    assert.ok(film(face, 'gain').hasClass('disabled'))
    assert.equal(face.find('span').attr('contenteditable'), 'false')
    assert.equal(film(face, 'sw').data('enabled'), true)

    gui.enable('gain')
    assert.equal(film(face, 'gain').data('enabled'), true)
})

test('a momentary addressing is momentary on the face', () => {
    const { gui } = plugin()
    gui.enable('sw')
    gui.addressPort('sw', true, 1)

    const face = gui.performanceIcon()
    assert.equal(film(face, 'sw').data('momentary'), 1)
    assert.equal(film(face, 'gain').data('momentary'), 0)
})

test('a control no longer addressed as momentary is not momentary on the face', () => {
    const { gui } = plugin()
    gui.addressPort('sw', true, 1)
    gui.enable('sw')

    assert.equal(film(gui.performanceIcon(), 'sw').data('momentary'), 0)
})
