// Read the rendered document only. All travel and scrolling use the keyboard.
(() => {
  const element = id => document.getElementById(id);
  const rect = node => node.getBoundingClientRect();
  const shown = node => !!node && rect(node).width > 0 && rect(node).height > 0 &&
    !node.closest('[hidden]') && getComputedStyle(node).visibility === 'visible';
  const text = id => shown(element(id)) ? element(id).textContent : null;
  const lines = node => {
    const range = document.createRange();
    range.selectNodeContents(node);
    return [...range.getClientRects()].filter(r => r.width > 0);
  };
  const destinationNode = element('destination');
  const noApplication = destinationNode?.querySelector('span:not(#inbox-compatibility)');
  const compatibility = element('inbox-compatibility');
  const scroller = document.scrollingElement;
  const decisionLines = {};
  const decisionRects = [];
  const bounds = boxes => boxes.length ? [
    Math.min(...boxes.map(box => box.left)), Math.min(...boxes.map(box => box.top)),
    Math.max(...boxes.map(box => box.right)), Math.max(...boxes.map(box => box.bottom))
  ] : null;
  for (const [name, node] of [['destination', destinationNode], ['noApplication', noApplication],
                              ['compatibility', compatibility]]) {
    if (!shown(node)) {
      decisionLines[name] = null;
      continue;
    }
    const parent = rect(destinationNode), box = rect(node);
    const range = document.createRange();
    range.selectNodeContents(node);
    if (node === destinationNode && shown(noApplication)) range.setEndBefore(noApplication);
    const rendered = [...range.getClientRects()].filter(line => line.width > 0);
    const fits = boundary => rendered.every(line =>
      line.left >= boundary.left - 1 && line.right <= boundary.right + 1 &&
      line.top >= boundary.top - 1 && line.bottom <= boundary.bottom + 1);
    decisionLines[name] = {
      count: rendered.length, contained: fits(box) && fits(parent),
      inView: rendered.every(line => line.left >= 0 && line.top >= 0 &&
        line.right <= scroller.clientWidth && line.bottom <= innerHeight),
      edges: {
        left: rendered.some(line => line.left < 0),
        top: rendered.some(line => line.top < 0),
        right: rendered.some(line => line.right > scroller.clientWidth),
        bottom: rendered.some(line => line.bottom > innerHeight)
      },
      bounds: bounds(rendered)
    };
    decisionRects.push(...rendered);
  }
  const button = (id, label) => {
    const node = element(id);
    return text(id) === label && !node.disabled && node.getAttribute('aria-disabled') !== 'true';
  };
  const active = document.activeElement;
  const focus = active.id;
  const style = getComputedStyle(active);
  const edge = parseFloat(style.outlineOffset) + parseFloat(style.outlineWidth);
  const ring = style.outlineStyle === 'solid' && parseFloat(style.outlineWidth) >= 2 &&
    rect(active).left >= edge && rect(active).right <= scroller.clientWidth - edge;
  const send = element('send');
  const sendStyle = getComputedStyle(send);
  const sendEdge = (parseFloat(sendStyle.outlineOffset) || 0) + (parseFloat(sendStyle.outlineWidth) || 0);
  const sendBox = rect(send);
  const outlineBox = {left: sendBox.left - sendEdge, top: sendBox.top - sendEdge,
    right: sendBox.right + sendEdge, bottom: sendBox.bottom + sendEdge};
  const union = bounds([...decisionRects, outlineBox]);
  const visual = window.visualViewport;
  const decisionGeometry = {
    layout: [scroller.clientWidth, innerHeight],
    visual: visual ? [visual.width, visual.height] : [innerWidth, innerHeight],
    offset: visual ? [visual.offsetLeft, visual.offsetTop] : [0, 0],
    scroll: scroller.scrollTop, maximum: scroller.scrollHeight - scroller.clientHeight,
    border: bounds([sendBox]), outline: bounds([outlineBox]), bounds: union,
    canFit: union[2] - union[0] <= scroller.clientWidth && union[3] - union[1] <= innerHeight
  };
  const fields = ['details-heading', 'title', 'source', 'job-id', 'url', 'time', 'back-to-decision'].map(element);
  const ordered = fields.every((node, i) => shown(node) &&
    (i === 0 || rect(node).top >= rect(fields[i-1]).bottom - 0.5));
  const clipped = [...fields, ...['destination', 'send', 'review-job-details'].map(element)]
    .filter(shown).some(node => {
      const box = rect(node);
      return box.left < 0 || box.right > scroller.clientWidth ||
        node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1 ||
        lines(node).some(r => r.left < box.left - 1 || r.right > box.right + 1 ||
          r.top < box.top - 1 || r.bottom > box.bottom + 1);
    });
  const nested = [...document.querySelectorAll('main, main *')].filter(shown).some(node => {
    const css = getComputedStyle(node);
    return (['scroll', 'auto'].includes(css.overflowY) && node.scrollHeight > node.clientHeight) ||
      (['scroll', 'auto'].includes(css.overflowX) && node.scrollWidth > node.clientWidth);
  });
  const warning = 'Saving upgrades the inbox. Older Kareero can’t open it.';
  const destination = 'To Browser inbox on this device. No application will be sent.';
  const landing = ['destination', 'details-heading'].every(id =>
    element(id).getAttribute('tabindex') === '-1' && !element(id).matches('button,a,[role=button]'));
  return {
    location: location.href, width: innerWidth, height: innerHeight,
    dark: matchMedia('(prefers-color-scheme: dark)').matches,
    visible: document.hasFocus() && document.visibilityState === 'visible',
    overflow: Math.max(0, scroller.scrollWidth - scroller.clientWidth), nested,
    focus, ring, top: Math.floor(rect(active).top - edge), bottom: Math.ceil(rect(active).bottom + edge),
    scroll: Math.round(scroller.scrollTop), ink: lines(element('read'))[0]?.height ?? 0,
    probe: window.toolbarProbe(), clipped, ordered, landing, decisionLines, decisionGeometry,
    sendable: button('send', 'Send to Kareero'),
    review: button('review-job-details', 'Review job details'),
    back: button('back-to-decision', 'Back to decision'),
    destination: text('destination') === destination + warning, warning: text('inbox-compatibility') === warning,
    observed: element('read-time').getAttribute('datetime'),
    title: text('title'), source: text('source'), jobId: text('job-id'), url: text('url'), when: text('time'),
    addressLines: lines(element('url')).length, titleLines: lines(element('title')).length,
    lastText: Math.ceil(rect(element('time')).bottom), firstText: Math.floor(rect(element('title')).top),
    heading: text('details-heading'),
    foreground: style.color, background: style.backgroundColor, outline: style.outlineColor,
    surface: getComputedStyle(document.documentElement).backgroundColor
  };
})()
