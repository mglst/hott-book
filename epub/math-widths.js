// Read a JSON array of MathML strings on stdin and write a JSON array of their
// natural widths in em (null where MathJax can't tell). Used by postprocess.py.
const {mathjax} = require('mathjax-full/js/mathjax.js');
const {MathML} = require('mathjax-full/js/input/mathml.js');
const {SVG} = require('mathjax-full/js/output/svg.js');
const {liteAdaptor} = require('mathjax-full/js/adaptors/liteAdaptor.js');
const {RegisterHTMLHandler} = require('mathjax-full/js/handlers/html.js');

const adaptor = liteAdaptor();
RegisterHTMLHandler(adaptor);
const svg = new SVG({fontCache: 'none'});
const doc = mathjax.document('', {InputJax: new MathML(), OutputJax: svg});
const EX = svg.font.params.x_height;  // em per ex

function width(mml) {
  try {
    const html = adaptor.innerHTML(doc.convert(mml, {display: true}));
    // Multi-line tables have a relative width and report it as a min-width.
    const min = html.match(/min-width: ([\d.]+)ex/);
    if (min) return min[1] * EX;
    const box = html.match(/viewBox="\S+ \S+ ([\d.]+)/);
    return box ? box[1] / 1000 : null;
  } catch (err) {
    console.error(`math-widths: ${err.message}`);
    return null;
  }
}

const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(input.map(width)));
