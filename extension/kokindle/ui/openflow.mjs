// The open flow of a book: conversion, KOSync pull, the jump, and the close watcher. Pure orchestration over an
// injected client and ui, so the order and the invariants are unit tested (tests/ui/openflow.test.mjs).
import { closeArgs, jumpedMessage, linkChoice, linkOffer, manualNoneMessage, syncDecision, withDeadline } from './logic.mjs';

// The network wait one open may add. The indexer bounds it itself (open-prep, 7 s wall time); this is the same figure for the
// re-pull after a Link.
export const PULL_MS = 7000;
// Python start-up and the lock, on top of PULL_MS, before the JS gives up on the one open-prep process.
export const START_MS = 5000;
// The status verb of a manual pull ("<verb> <title>…").
const PULLING = 'Pulling progress for';

const COULD_NOT_JUMP = 'Could not jump to the synced position';

// Waits for the reader, then jumps. Never rejects. skipPush: the jump did not happen, so the close push would overwrite the
// other device's newer position with the local one.
async function jump(client, pull, readyP, ui) {
  try {
    const ready = await readyP;
    const jumped = ready && await client.gotoPosition(pull.remote.offset).then(() => true, () => false);
    const note = jumped ? jumpedMessage(pull.remote, pull.remote.approx) : COULD_NOT_JUMP;
    ui.status(note);
    return { note, skipPush: !jumped, jumpedTo: jumped ? pull.remote.offset : undefined };
  } catch {
    ui.status(COULD_NOT_JUMP);
    return { note: COULD_NOT_JUMP, skipPush: true };
  }
}

const COULD_NOT_LINK = 'Could not link this book';
const LINKED_NO_ANSWER = "Linked. Couldn't fetch its position; open again to sync";
const UNPLACED_LINK = 'Linked copy found, but this book has no position map yet';

// The one indexer process of an open: conversion, pull and lookup (open-prep). ms: how long to wait for it, null for no limit
// (a conversion is under way). Resolves null when it timed out or failed, unless `strict`: then a failure is thrown, with the
// pull's own reason when the server could not be asked (a manual pull shows it).
async function prep(client, item, flags, ms, strict) {
  try {
    const call = client.run('open-prep', [item.path], flags);
    const res = ms == null ? await call : await withDeadline(call, ms, null);
    if (strict && res && !res.pull && res.pull_error) throw new Error(res.pull_error);
    return res;
  } catch (e) {
    if (strict) throw e;
    return null;
  }
}

// After the first pull of a book the server knows nothing about: offers a link to the one other copy of it (the lookup `found`).
// Resolves true when a link was stored and the pull must be repeated under it. Never rejects. ui.askLink resolves
// 'link' | 'later' | 'never'.
async function offerLink({ client, item, pull, manual, ui, found }) {
  if (!linkOffer(pull, manual)) return false;
  const choice = linkChoice(found);
  if (choice.kind !== 'ask') return false;
  try {
    const answer = await ui.askLink(choice.candidate);
    if (answer === 'never') await client.run('kosync-link', [item.path, '-']);
    if (answer !== 'link') return false;
    await client.run('kosync-link', [item.path, choice.candidate.document]);
    return true;
  } catch {
    ui.status(COULD_NOT_LINK);
    return false;
  }
}

// Resolves true when the book was opened. ui: { say(verb), status(text), ask(pull) -> Promise<boolean>, askLink(candidate),
// linkSeen(path) -> boolean, watch(extra) }.
// watch starts the close watcher; it is called as soon as the book is open, never after the jump, so leaving the reader during
// the jump cannot lose the close event. extra (closeOn): { path, push: async () -> {path, force} | undefined, note: async () -> text };
// push undefined means the jump did not happen: the close must not push the position.
// A jump records its target (jumpedTo) in the close push, so the indexer can skip a position that was not read past.
// manual: the Pull progress action: nothing to apply is reported and the book is not opened; a pull error is thrown.
// One indexer process (open-prep) does the conversion, the pull and the lookup for another copy; python start-up is what an open
// costs on the Kindle. It waits for the server no longer than PULL_MS and has no limit while it converts (not cached). A
// timeout or failure opens the book plainly, converting on its own if open-prep did not. The re-pull after a Link is its own
// kosync-pull, once per book.
// mode 'convert' (EPUB, CBZ) opens the converted copy; 'native' (a sideloaded MOBI) opens the file in place. With sync on, both
// take the same path: pull, offer a link, ask or jump, open, push on close.
export async function openFlow({ client, item, mode, syncOn, closeOn = syncOn, manual, ui, pullMs = PULL_MS, startMs = START_MS }) {
  // closeOn: the close watcher runs although nothing is pulled (Sync automatically off, or only Readest is signed in).
  if (mode === 'native' && !syncOn) {
    ui.say('Opening');
    await client.openBook(item.path);
    ui.watch(closeOn ? { path: item.path, push: async () => ({ path: item.path, force: false }), note: async () => undefined } : undefined);
    return true;
  }
  const convert = mode === 'convert';
  const cached = convert ? await client.isConverted(item.path).catch(() => false) : true;
  ui.say(manual ? PULLING : cached ? 'Opening' : 'Preparing');
  let converted = null;
  let pull = null;
  let found = null;
  if (syncOn) {
    const lookup = !manual && !ui.linkSeen(item.path);
    const flags = ['--sync', ...(manual ? ['--manual'] : convert ? ['--convert'] : []), ...(lookup ? ['--lookup'] : [])];
    const limit = convert && !cached && !manual ? null : pullMs + startMs;
    const res = await prep(client, item, flags, limit, manual);
    if (res) ({ convert: converted, pull, candidates: found } = res);
    // The map of a book that was never converted does not exist yet, so the first answer has no offset: convert and ask again.
    if (manual && convert && !cached && pull && pull.remote && !pull.remote.same && pull.remote.offset == null) {
      ui.say('Preparing');
      const full = await prep(client, item, ['--sync', '--convert'], null, true);
      converted = full.convert;
      pull = full.pull;
    }
  } else {
    converted = await client.convertBook(item.path);
  }
  let relinkFailed = false;
  if (syncOn && await offerLink({ client, item, pull, manual, ui, found })) {
    ui.say('Opening');
    pull = await withDeadline(client.run('kosync-pull', [item.path]).catch(() => null), pullMs, null);
    relinkFailed = !pull;
  }
  let decision = syncDecision(pull);
  if (manual && decision === 'none') {
    ui.status(manualNoneMessage(pull));
    return false;
  }
  let force = false;
  if (decision === 'ask-back') {
    if (await ui.ask(pull)) decision = 'jump';
    else { force = true; decision = 'none'; }
    ui.say('Opening');
  }
  // A linked copy's position that cannot be placed (this book has no map and no length): say so, rather than open as if nothing
  // was found.
  const unplaced = decision === 'none' && Boolean(pull && pull.linked && pull.remote && pull.remote.offset == null);
  const notice = relinkFailed ? LINKED_NO_ANSWER : unplaced ? UNPLACED_LINK : undefined;
  if (notice) ui.status(notice);
  const jumping = decision === 'jump' || decision === 'approx-jump';
  // open-prep gave no conversion (a manual pull, or it was too slow): convert now, before the reader starts.
  if (convert && !converted) converted = await client.convertBook(item.path);
  // Listen before opening, so the reader's first position update cannot be missed.
  const readyP = jumping ? client.waitReaderReady().catch(() => false) : null;
  ui.say('Opening');
  if (convert) await client.openFile(converted.out); else await client.openBook(item.path);
  const done = jumping ? jump(client, pull, readyP, ui) : Promise.resolve({ note: notice, skipPush: false });
  ui.watch(closeOn ? {
    path: item.path,
    push: async () => {
      const j = await done;
      if (j.skipPush) return undefined;
      return j.jumpedTo == null ? { path: item.path, force } : { path: item.path, force, jumpedTo: j.jumpedTo };
    },
    note: async () => (await done).note,
  } : undefined);
  return true;
}

// The close of a book opened here, after the reader paused and the library refreshed: ONE readest-close call (push, highlights,
// reading time; each follows its own switch in the indexer). Silent: a failure is dropped. extra: the watcher's (see openFlow, plus
// opened: async () -> {path, at, uptime}); closed: {at, uptime} taken at the pause. A jump that never settles is bounded and then
// leaves the position unpushed.
export async function closeBook({ client, extra, closed, jumpWaitMs = 90000, alive = () => true }) {
  const push = await withDeadline(extra.push(), jumpWaitMs, undefined).catch(() => undefined);
  if (!alive()) return;
  const opened = await extra.opened().catch(() => ({ path: extra.path, at: Math.floor(Date.now() / 1000), uptime: null }));
  const { args, flags } = closeArgs(push, opened, closed);
  await client.run('readest-close', args, flags).catch(() => null);
}
