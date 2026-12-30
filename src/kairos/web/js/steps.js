// What a session did between two of its sentences, as one line made by plain code from the kinds of steps its
// runner names (runner/agents/claude_code.py): "Looked in 9 files", "Changed 2 files, ran the tests: 212 passed".
// No model and no imports, so that it is tested by itself. A kind it does not know is one of the "other steps",
// never lost; what failed is always said in the line, never only inside it.

const KNOWN = ['read', 'search', 'change', 'test', 'run', 'web', 'kairos', 'agent', 'plan', 'passed', 'failed'];
const OUTCOME = ['passed', 'failed']; // what a step gave back: it is said with the step, it is no step itself
const TESTS = /\b\d+ (passed|failed)\b/;

const counted = (n, one, more = `${one}s`) => `${n} ${n === 1 ? one : more}`;
const times = (n) => (n === 1 ? 'once' : n === 2 ? 'twice' : `${n} times`);
// The file or the command a step was about: the text after the name of its tool.
const about = (line) => line.text.split(' ').slice(1).join(' ');

// The parts of a session's log in order: a sentence, a fold of the steps between two sentences, or a line that
// stands by itself (trouble, or what a person said). A fold is known by its first line, so that it keeps its
// place while lines are added to it.
export function fold(lines) {
  const out = [];
  for (const line of lines) {
    if (line.kind === 'tool') {
      const last = out.at(-1);
      if (last?.steps) last.steps.push(line);
      else out.push({ key: `steps-${line.id}`, steps: [line] });
    } else out.push({ key: `line-${line.id}`, line });
  }
  return out.map((part) => (part.steps ? { ...part, ...said(part.steps) } : part));
}

// The words of one fold, and whether something in it failed.
export function said(steps) {
  const n = {};
  const files = { read: new Set(), change: new Set() };
  const tested = []; // every run of the tests, in order: a run that failed stays said when a later one passes
  let failures = 0;
  for (const one of steps) {
    const kind = KNOWN.includes(one.step) ? one.step : 'other';
    if (kind === 'passed' || kind === 'failed') {
      if (TESTS.test(one.text)) tested.push(one.text);
      else if (kind === 'failed') failures += 1;
      continue;
    }
    n[kind] = (n[kind] || 0) + 1;
    if (files[kind]) files[kind].add(about(one) || one.id);
  }
  if (tested.length && !n.test) n.test = 1; // a result of tests, from a command the runner did not know as one
  const parts = [
    n.read && `looked in ${counted(files.read.size, 'file')}`,
    n.search && `searched ${times(n.search)}`,
    n.change && `changed ${counted(files.change.size, 'file')}`,
    n.test && `ran the tests${tested.length ? `: ${tested.join(', then ')}` : ''}`,
    n.run && `ran ${counted(n.run, 'command')}`,
    n.web && `read ${counted(n.web, 'page')} on the web`,
    n.kairos && `${counted(n.kairos, 'step')} in Kairos`,
    n.agent && `asked ${counted(n.agent, 'helper')}`,
    n.plan && 'kept its list of what to do',
    failures && `${counted(failures, 'step')} failed`,
    n.other && `${counted(n.other, 'other step')}`,
  ].filter(Boolean);
  const words = parts.join(', ');
  return { words: words.charAt(0).toUpperCase() + words.slice(1), failed: failures > 0 || tested.some((run) => /[1-9]\d* failed\b/.test(run)) };
}

// What one line of a fold says when it is open: the tool and what it was about, or what a step gave back.
export function stepLine(line) {
  if (OUTCOME.includes(line.step)) return { name: line.step === 'failed' ? 'Failed' : 'Passed', what: line.text, failed: line.step === 'failed' };
  const [name, ...rest] = line.text.split(' ');
  return { name: name.replace(/^mcp__kairos__/, 'kairos ').replace(/_/g, ' '), what: rest.join(' '), failed: false };
}
