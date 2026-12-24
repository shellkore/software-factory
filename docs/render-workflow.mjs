/** Regenerate with node docs/render-workflow.mjs from the repository root. */
import { writeFileSync } from 'node:fs';
import { bot } from '../src/software_factory/web/art.js';

const parts = [`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 565" width="1120" height="565" role="img" aria-labelledby="title desc">
<title id="title">Software Factory · SQLite build</title>
<desc id="desc">After research, story and brief approvals, the frontend starts alongside database optimization. The checked migration unlocks backend work. The combined build goes through testing, validation and human review.</desc>
<style>
text{font:600 17px 'Segoe UI',Arial,sans-serif;fill:#17284a}
.small{font:400 16px 'Segoe UI',Arial,sans-serif;fill:#465c7b}
.tag{font:bold 14px 'Segoe UI',Arial,sans-serif;letter-spacing:2px;fill:#4857af}
.gate{fill:#864c09;font-size:17px}
.flow{stroke:#92a7c5;stroke-width:2.5;fill:none;marker-end:url(#arrow)}
.trace{stroke:#5256eb;stroke-width:4;stroke-dasharray:1;stroke-dashoffset:1;fill:none;opacity:0}
.glow{opacity:0;fill:#edeeff;stroke:#5856e9;stroke-width:3}
@media (prefers-reduced-motion:no-preference) {
.trace{animation:travel 14s linear infinite}
.glow{animation:focus 14s ease-in-out infinite}
}
@keyframes travel{0%{opacity:1;stroke-dashoffset:1}4%,6%{opacity:1;stroke-dashoffset:0}9%,100%{opacity:0;stroke-dashoffset:0}}
@keyframes focus{0%,12%,100%{opacity:0}2%,8%{opacity:1}}
</style>
<defs>
<marker id="arrow" orient="auto" markerWidth="5" markerHeight="6" refX="4" refY="3"><path d="M0 0L5 3 0 6Z" fill="#92a7c5"/></marker>
<pattern id="grid" width="16" height="16" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="#dfe7f5"/></pattern>
</defs>
<rect width="1120" height="565" rx="20" fill="#f6f9ff"/>
<rect width="1120" height="565" rx="20" fill="url(#grid)"/>
<rect x="1" y="1" width="1118" height="563" rx="20" fill="none" stroke="#d6e0f0"/>
<text x="32" y="37" class="tag">01   PLAN</text>
<text x="1086" y="37" text-anchor="end" class="small">SQLite build  ·  8 agents</text>
<text x="32" y="194" class="tag">02   BUILD IN PARALLEL</text>
<text x="292" y="435" class="tag">03   VERIFY &amp; REVIEW</text>`];

function link(d, delay) {
  parts.push(`<path class="flow" d="${d}"/><path class="trace" pathLength="1" style="animation-delay:${delay}s" d="${d}"/>`);
}
function card(x, y, w, delay, content, fill = '#fff', stroke = '#c9d6ea') {
  parts.push(`<g transform="translate(${x} ${y})">
<rect y="4" width="${w}" height="82" rx="14" fill="#e3eaf6"/>
<rect width="${w}" height="82" rx="14" fill="${fill}" stroke="${stroke}" stroke-width="1.5"/>
<rect class="glow" width="${w}" height="82" rx="14" style="animation-delay:${delay}s"/>
${content}</g>`);
}
function agent(i, x, y, w, name, task, delay) {
  const icon = bot(i).replace('<svg ', '<svg x="10" y="16" width="50" height="50" ');
  card(x,y,w,delay, `${icon}<text x="67" y="36">${name}</text><text x="67" y="59" class="small">${task}</text>`);
}
function gate(x,y,w,action,subject,delay) {
  card(x,y,w,delay, `<path d="M25 28l13 13-13 13-13-13Z" fill="#ffcf76" stroke="#c1780c"/>
<path d="M19 41l4 4 8-9" stroke="#7d4507" stroke-width="2.5" fill="none"/>
<text x="46" y="36" class="gate">${action}</text><text x="46" y="57" class="gate">${subject}</text>`, '#fff8e8','#e6bf76');
}

link('M240 101H278',0.65);
link('M483 101H523',1.75);
link('M666 101H695',2.85);
link('M924 101H950',3.95);
link('M1022 143V238Q1022 255 1005 255H913',5.05);
link('M1022 143V350Q1022 367 1005 367H767',5.05);
link('M648 255H551',6.75);
link('M308 255H150Q135 255 135 270V357',7.95);
link('M505 367H145',7.95);
link('M135 367V453',8.55);
link('M238 501H287',9.55);
link('M503 501H550',10.65);
link('M756 501H803',11.75);
link('M944 501H979',12.85);
parts.push(`<circle cx="135" cy="367" r="7" fill="#565cda" stroke="white" stroke-width="2"/>
<text x="154" y="350" class="small">Integration checks</text>`);
agent(0,32,60,208,'Researcher','Map the code',0);
agent(1,283,60,200,'Story writer','Define criteria',1.1);
gate(528,60,138,'Approve','story',2.2);
agent(2,700,60,224,'Project manager','Plan tasks',3.3);
gate(955,60,134,'Approve','brief',4.4);
agent(7,648,214,260,'Database engineer','Optimize, then migrate',5.5);
agent(3,308,214,238,'Backend engineer','Implement export',7.2);
agent(4,505,326,257,'Frontend engineer','Build from the contract',5.5);
gate(32,460,206,'Start','verification',9);
agent(5,292,460,211,'Test verifier','Check criteria',10);
agent(6,555,460,201,'Validator','Review results',11.1);
gate(808,460,136,'Approve','changes',12.2);
card(984,460,105,13.3,'<path d="M39 24l9 9 18-19" stroke="#07825b" stroke-width="4" fill="none"/><text x="52" y="62" text-anchor="middle">Patch</text>', '#e5faf2','#79cdb2');
parts.push('</svg>');
writeFileSync(new URL('agent-flow.svg', import.meta.url), parts.join('\n') + '\n');
