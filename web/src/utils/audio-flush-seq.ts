// Every stream flush that carries audio gets an id from this one sequence
// (RC-275, RC-292): the player is fed once per id, even when two flushes carry
// the same audio string, and every chat driver draws from it, so an id never
// repeats across drivers or streams within a page session.
let lastAudioFlushSeq = 0;

export function nextAudioFlushSeq(): number {
  lastAudioFlushSeq += 1;
  return lastAudioFlushSeq;
}
