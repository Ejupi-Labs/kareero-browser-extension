import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import test from 'node:test';

const measurement = readFileSync(new URL('./toolbar-decision/measure-popup.js', import.meta.url), 'utf8');

function observe(line) {
  const box = (left, top, right, bottom) => ({left, top, right, bottom, width: right - left, height: bottom - top});
  const nodes = new Map();
  const element = id => {
    if (!nodes.has(id)) nodes.set(id, {
      id, closest: () => null, matches: () => false, getAttribute: () => '-1', querySelector: () => null,
      getBoundingClientRect: () => id === 'destination' ? box(0, 0, 320, 389) : box(20, 100, 300, 150),
    });
    return nodes.get(id);
  };
  element('destination').querySelector = () => element('no-application');
  const scroller = {clientWidth: 319, clientHeight: 388, scrollWidth: 319, scrollHeight: 900, scrollTop: 717};
  const document = {
    scrollingElement: scroller, documentElement: element('html'), activeElement: element('send'),
    getElementById: element, querySelectorAll: () => [], hasFocus: () => true, visibilityState: 'visible',
    createRange() {
      let node;
      return {
        selectNodeContents(value) { node = value; }, setEndBefore() {},
        getClientRects() { return [node.id === 'destination' ? box(...line) : box(20, 100, 300, 150)]; },
      };
    },
  };
  return runInNewContext(measurement, {
    document, innerWidth: 320, innerHeight: 389, location: {href: 'about:blank'},
    matchMedia: () => ({matches: false}),
    getComputedStyle: () => ({visibility: 'visible', outlineWidth: '2px', outlineOffset: '3px'}),
    window: {toolbarProbe: () => ({})},
  });
}

test('stock decision edge flags preserve its unrounded viewport predicate', () => {
  for (const [bounds, expected] of [
    [[-0.001, 70, 315, 90], 'left'],
    [[10, -0.001, 315, 90], 'top'],
    [[10, 70, 319.001, 90], 'right'],
    [[10, 70, 315, 389.001], 'bottom'],
    [[0, 0, 319, 389], null],
  ]) {
    const {decisionLines, decisionGeometry} = observe(bounds);
    const line = decisionLines.destination;
    assert.equal(line.contained, true);
    assert.equal(line.inView, expected === null);
    assert.deepEqual(Object.keys(line.edges).filter(edge => line.edges[edge]), expected ? [expected] : []);
    if (expected === 'top') {
      assert.equal(decisionGeometry.canFit, true, 'a clipped decision can still fit after scrolling');
    }
  }
});
