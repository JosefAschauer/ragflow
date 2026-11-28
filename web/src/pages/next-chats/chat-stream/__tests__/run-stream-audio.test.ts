/**
 * Fork pins (RC-249, invariant 263): the stream driver coalesces chunks per
 * AnswerFlushIntervalMs; a chunk's `audio_binary` must reach the store exactly
 * once and must never be erased by a later chunk in the same window that
 * carries no audio (the backend's final carries `audio_binary: null`).
 */
import { runChatCompletionStream } from '../run-stream';

type Step = { at: number; chunk?: Record<string, any>; abort?: boolean };

// jest.mock factories may only reach variables prefixed with `mock`.
let mockSteps: Step[] = [];
let mockNow = 0;
const mockApplyAnswer = jest.fn();

jest.mock('@/services/chat-completion-stream', () => ({
  requestChatCompletionStream: jest.fn(async () => ({
    clone: () => ({}),
    status: 200,
  })),
  readJsonSafely: jest.fn(async () => undefined),
  parseCompletionEventStream: jest.fn(async function* () {
    for (const step of mockSteps) {
      mockNow = step.at;
      if (step.abort) {
        throw new DOMException('aborted', 'AbortError');
      }
      yield step.chunk;
    }
  }),
}));

jest.mock('../store', () => ({
  useChatStreamStore: {
    getState: () => ({
      beginStream: () => true,
      applyAnswer: mockApplyAnswer,
      endStream: () => undefined,
    }),
  },
}));

const delta = (answer: string, audio?: string | null) =>
  audio === undefined
    ? { answer, reference: {}, final: false }
    : { answer, reference: {}, audio_binary: audio, final: false };
const final = (audio?: string | null) =>
  audio === undefined
    ? { answer: 'done', reference: {}, final: true }
    : { answer: 'done', reference: {}, audio_binary: audio, final: true };

// The first chunk always flushes (lastFlushAt starts at 0), so every window
// under test opens with a text-only chunk at t=1000; later chunks at t=1000
// stay inside that chunk's window unless they are final.
const opener: Step = { at: 1000, chunk: delta('') };

async function run(stepList: Step[]) {
  mockSteps = stepList;
  const result = await runChatCompletionStream({
    conversationId: 'c1',
    question: '',
  });
  return {
    result,
    audios: mockApplyAnswer.mock.calls.map(([, answer]) => answer.audio_binary),
  };
}

beforeEach(() => {
  mockApplyAnswer.mockClear();
  mockNow = 0;
  jest.spyOn(Date, 'now').mockImplementation(() => mockNow);
});

afterEach(() => {
  jest.restoreAllMocks();
});

describe('runChatCompletionStream audio within one flush window (RC-249)', () => {
  it('keeps a delta audio when the null-audio final follows in the same window', async () => {
    const { audios } = await run([
      opener,
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 1000, chunk: final(null) },
    ]);
    expect(audios).toEqual([undefined, 'aa11']);
  });

  it('concatenates two delta audios in arrival order', async () => {
    const { audios } = await run([
      opener,
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 1000, chunk: delta('b', 'bb22') },
      { at: 1000, chunk: final(null) },
    ]);
    expect(audios).toEqual([undefined, 'aa11bb22']);
  });

  it('keeps audio that follows a null-audio marker chunk', async () => {
    const { audios } = await run([
      opener,
      { at: 1000, chunk: delta('', null) },
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 1000, chunk: final() },
    ]);
    expect(audios).toEqual([undefined, 'aa11']);
  });

  it('is not erased by a chunk with an empty-string audio or no audio key', async () => {
    const { audios } = await run([
      opener,
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 1000, chunk: delta('b', '') },
      { at: 1000, chunk: delta('c') },
      { at: 1000, chunk: final(null) },
    ]);
    expect(audios).toEqual([undefined, 'aa11']);
  });

  it('hands a flushed audio to the store once, not again in the next window', async () => {
    const { audios } = await run([
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 2000, chunk: delta('b', null) },
      { at: 3000, chunk: final(null) },
    ]);
    expect(audios).toEqual(['aa11', null, null]);
  });

  it('keeps buffered audio when a later non-final chunk closes the window by time', async () => {
    const { audios } = await run([
      opener,
      { at: 1010, chunk: delta('a', 'aa11') },
      { at: 2000, chunk: delta('b', null) },
      { at: 3000, chunk: final(null) },
    ]);
    expect(audios).toEqual([undefined, 'aa11', null]);
  });

  it('appends a final audio to the audio already buffered in its window', async () => {
    const { audios } = await run([
      opener,
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 1000, chunk: final('ff00') },
    ]);
    expect(audios).toEqual([undefined, 'aa11ff00']);
  });

  it('delivers buffered audio on abort through the finally flush', async () => {
    const { audios, result } = await run([
      opener,
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 1000, abort: true },
    ]);
    expect(result.aborted).toBe(true);
    expect(audios).toEqual([undefined, 'aa11']);
  });

  it('keeps the audio of a single-shot final answer', async () => {
    const { audios } = await run([{ at: 1000, chunk: final('ff00') }]);
    expect(audios).toEqual(['ff00']);
  });

  it('leaves newest-wins unchanged when no chunk in the window has audio', async () => {
    const { audios } = await run([
      opener,
      { at: 1000, chunk: delta('a', null) },
      { at: 1000, chunk: final(null) },
    ]);
    expect(audios).toEqual([undefined, null]);
  });
});

// RC-275: each flush that carries audio gets its own flush id, so the player
// is fed once per flush even when two consecutive flushes carry the same audio.
describe('runChatCompletionStream audio flush ids (RC-275)', () => {
  const seqs = () =>
    mockApplyAnswer.mock.calls.map(([, answer]) => answer.audioSeq);

  it('gives two consecutive flushes with identical audio distinct ids', async () => {
    const { audios } = await run([
      { at: 1000, chunk: delta('a', 'aa11') },
      { at: 2000, chunk: delta('b', 'aa11') },
      { at: 3000, chunk: final(null) },
    ]);
    expect(audios).toEqual(['aa11', 'aa11', null]);
    const [first, second, third] = seqs();
    expect(typeof first).toBe('number');
    expect(second).toBeGreaterThan(first);
    expect(third).toBeUndefined();
  });

  it('never stamps a flush without audio', async () => {
    await run([
      opener,
      { at: 1000, chunk: delta('a', null) },
      { at: 2000, chunk: delta('b', '') },
      { at: 3000, chunk: final(null) },
    ]);
    expect(seqs()).toEqual([undefined, undefined, undefined]);
    expect(
      mockApplyAnswer.mock.calls.every(([, answer]) => !('audioSeq' in answer)),
    ).toBe(true);
  });

  it('never repeats an id across two streams', async () => {
    await run([{ at: 1000, chunk: final('aa11') }]);
    const [firstRun] = seqs();
    mockApplyAnswer.mockClear();
    await run([{ at: 1000, chunk: final('aa11') }]);
    const [secondRun] = seqs();
    expect(secondRun).toBeGreaterThan(firstRun);
  });
});
