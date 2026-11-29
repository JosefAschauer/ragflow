/**
 * RC-292 pin 14: both chat drivers (run-stream's flush, the legacy SSE hook's
 * frame) draw their audio flush ids from this one sequence, so the speech
 * player's fed-flush record never confuses two drivers' flushes.
 */
import { nextAudioFlushSeq } from './audio-flush-seq';

describe('nextAudioFlushSeq', () => {
  it('never repeats an id', () => {
    const ids = [nextAudioFlushSeq(), nextAudioFlushSeq(), nextAudioFlushSeq()];
    expect(new Set(ids).size).toBe(3);
    expect(ids[1]).toBeGreaterThan(ids[0]);
  });

  it('is the only id source of both drivers', () => {
    const fs = jest.requireActual<typeof import('node:fs')>('node:fs');
    const path = jest.requireActual<typeof import('node:path')>('node:path');
    for (const driver of [
      '../pages/next-chats/chat-stream/run-stream.ts',
      '../hooks/logic-hooks.ts',
    ]) {
      const source = fs.readFileSync(path.join(__dirname, driver), 'utf8');
      expect(source).toContain('nextAudioFlushSeq()');
      expect(source).not.toMatch(/\+\+\w*(?:Seq|seq)\b/);
    }
  });
});
