/**
 * RC-281 pins: the shared/multi-chat SSE hook hands every audio segment to the
 * message list once, and the player (real useSpeech, mocked SpeechPlayer) is
 * fed each segment once, whether React batches several frames into one render
 * or renders them one by one. Each `act` below is one render batch: frames
 * pushed inside one `act` arrive in one network read.
 */
import { useSpeech } from '@/components/message-item/hooks';
import { MessageType } from '@/constants/chat';
import { IMessage } from '@/interfaces/database/chat';
import { act, renderHook } from '@testing-library/react';
import { StrictMode, useEffect } from 'react';
import {
  useSelectDerivedMessages,
  useSendMessageWithSse,
} from '../logic-hooks';

const mockFeed = jest.fn();
// The player's init() resolves on this gate (RC-292 pin 15 holds it open).
const mockInit: { gate: Promise<void> } = { gate: Promise.resolve() };

jest.mock('openai-speech-stream-player', () => ({
  SpeechPlayer: jest.fn().mockImplementation(() => ({
    init: jest.fn(() => mockInit.gate),
    feed: mockFeed,
    pause: jest.fn(),
  })),
}));

jest.mock('@/hooks/use-chat-request', () => ({
  useDeleteMessage: () => ({ deleteMessage: jest.fn(), loading: false }),
  useFeedback: () => ({ feedback: jest.fn(), loading: false }),
}));

beforeAll(() => {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const web = require('node:stream/web');
  Object.assign(globalThis, {
    ReadableStream: globalThis.ReadableStream ?? web.ReadableStream,
    TextDecoderStream: globalThis.TextDecoderStream ?? web.TextDecoderStream,
  });
  (globalThis as any).MediaSource = { isTypeSupported: () => true };
});

let streams: {
  push: (...frames: object[]) => void;
  pushRaw: (raw: string) => void;
  close: () => void;
}[];
let bodies: any[];

beforeEach(() => {
  mockFeed.mockClear();
  mockInit.gate = Promise.resolve();
  streams = [];
  bodies = [];
  (globalThis as any).fetch = jest.fn(async (_url: string, init: any) => {
    bodies.push(JSON.parse(init.body));
    let controller: ReadableStreamDefaultController;
    const body = new ReadableStream({
      start(c) {
        controller = c;
      },
    });
    streams.push({
      push: (...frames) =>
        controller.enqueue(
          Buffer.from(
            frames
              .map((d) => `data: ${JSON.stringify({ code: 0, data: d })}\n\n`)
              .join(''),
          ),
        ),
      pushRaw: (raw) => controller.enqueue(Buffer.from(raw)),
      close: () => controller.close(),
    });
    init.signal?.addEventListener('abort', () =>
      controller.error(new DOMException('Aborted', 'AbortError')),
    );
    return { body, clone: () => ({ json: async () => ({ code: 0 }) }) };
  });
});

const fedHex = () =>
  mockFeed.mock.calls.map(([units]) => Buffer.from(units).toString('hex'));

const settle = async () => {
  for (let i = 0; i < 10; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
};

// The consumers' wiring (use-send-shared-message, use-send-single-message):
// every committed answer with text replaces the trailing assistant message,
// and the message's group button feeds the player through useSpeech.
function useHarness() {
  const sse = useSendMessageWithSse();
  const derived = useSelectDerivedMessages();
  const { addNewestAnswer } = derived;
  useEffect(() => {
    if (sse.answer.answer) {
      addNewestAnswer(sse.answer);
    }
  }, [sse.answer, addNewestAnswer]);
  const last = derived.derivedMessages.at(-1);
  useSpeech(last?.content ?? '', last?.audio_binary, last?.audioSeq);
  return { ...sse, ...derived };
}

async function mount(strict = false) {
  const hook = renderHook(() => useHarness(), {
    wrapper: strict ? StrictMode : undefined,
  });
  await act(async () => settle());
  return hook;
}

async function startSend(hook: Awaited<ReturnType<typeof mount>>) {
  let finished: Promise<unknown> = Promise.resolve();
  await act(async () => {
    hook.result.current.addNewestQuestion({
      id: `q${streams.length}`,
      role: MessageType.User,
      content: 'q',
    } as IMessage);
    finished = hook.result.current.send('/api/v1/chatbots/x/completions', {
      conversation_id: 'c1',
      question: 'q',
    });
    await settle();
  });
  // Wrapped: returning the bare promise from this async function would make
  // the caller wait for the stream to close.
  return { finished };
}

async function read(...frames: object[]) {
  await act(async () => {
    streams.at(-1)!.push(...frames);
    await settle();
  });
}

const text = (answer: string, audio?: string | null, final = false) => ({
  answer,
  audio_binary: audio,
  id: null,
  final,
});

describe.each([
  ['plain', false],
  ['StrictMode', true],
])('useSendMessageWithSse audio segments (RC-281, %s)', (_name, strict) => {
  it('keeps every segment of frames batched into one render', async () => {
    const hook = await mount(strict);
    await startSend(hook);
    await read(text('a', 'aa11'), text('b', 'bb22'), text('c', 'cc33'));
    expect(fedHex()).toEqual(['aa11bb22cc33']);
    expect(hook.result.current.derivedMessages.at(-1)?.content).toBe('abc');
  });

  it('feeds identical audio of two separate renders twice', async () => {
    const hook = await mount(strict);
    await startSend(hook);
    await read(text('a', 'aa11'));
    await read(text('b', 'aa11'));
    expect(fedHex()).toEqual(['aa11', 'aa11']);
  });

  it('does not feed again on a later commit without audio', async () => {
    const hook = await mount(strict);
    await startSend(hook);
    await read(text('a', 'aa11'));
    await read(text('b', null));
    await read(text('c'));
    expect(fedHex()).toEqual(['aa11']);
    expect(hook.result.current.derivedMessages.at(-1)?.content).toBe('abc');
  });

  it('keeps a segment when an audio-less final lands in the same render', async () => {
    const hook = await mount(strict);
    await startSend(hook);
    await read(text('a', 'aa11'), text('', null, true));
    expect(fedHex()).toEqual(['aa11']);
  });

  it("feeds a final frame's own audio after the text (Go chatbot shape)", async () => {
    const hook = await mount(strict);
    await startSend(hook);
    await read(text('a'));
    await read(text('', 'ff00', true));
    expect(fedHex()).toEqual(['ff00']);
    expect(hook.result.current.derivedMessages.at(-1)?.content).toBe('a');
  });

  it('carries audio that arrived before any text to the first text', async () => {
    const hook = await mount(strict);
    await startSend(hook);
    await read(text('', 'aa11'));
    expect(fedHex()).toEqual([]);
    await read(text('a'));
    expect(fedHex()).toEqual(['aa11']);
  });

  it('never stamps an answer without audio', async () => {
    const hook = await mount(strict);
    await startSend(hook);
    await read(text('a'));
    expect(hook.result.current.answer.audioSeq).toBeUndefined();
    await read(text('b', ''), text('c', null, true));
    expect(hook.result.current.answer.audioSeq).toBeUndefined();
    expect(hook.result.current.derivedMessages.at(-1)).not.toHaveProperty(
      'audioSeq',
    );
    expect(fedHex()).toEqual([]);
  });
});

describe('useSendMessageWithSse send start (RC-281)', () => {
  it("drops the previous stream's undelivered audio", async () => {
    const hook = await mount();
    const { finished: first } = await startSend(hook);
    await read(text('', 'aa11'));
    await act(async () => {
      streams.at(-1)!.close();
      await first;
    });
    await startSend(hook);
    await read(text('b'));
    expect(fedHex()).toEqual([]);
  });

  it('starts a send within the reset delay without the old text', async () => {
    const hook = await mount();
    const { finished: first } = await startSend(hook);
    await read(text('old'));
    await act(async () => {
      streams.at(-1)!.close();
      await first;
    });
    await startSend(hook);
    await read(text('new'));
    expect(hook.result.current.answer.answer).toBe('new');
    // The previous stream's 1 s reset must not blank the running answer.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 1100));
    });
    expect(hook.result.current.answer.answer).toBe('new');
  });

  it('drops audio left pending by an aborted stream', async () => {
    const hook = await mount();
    const { finished: first } = await startSend(hook);
    await read(text('', 'aa11'));
    await act(async () => {
      hook.result.current.stopOutputMessage();
      await first;
    });
    await startSend(hook);
    await read(text('b'));
    expect(fedHex()).toEqual([]);
  });
});

describe('useSendMessageWithSse stream shapes (RC-281)', () => {
  it('feeds a final with the full text, its audio and a server id once', async () => {
    const hook = await mount();
    await startSend(hook);
    await read(text('a', 'aa11'));
    await read({
      answer: 'a full',
      audio_binary: 'ff00',
      id: 'srv-1',
      final: true,
    });
    expect(fedHex()).toEqual(['aa11', 'ff00']);
    expect(hook.result.current.derivedMessages.at(-1)?.content).toBe('a full');
  });

  it('joins two audio frames of one render after an earlier delivered one', async () => {
    const hook = await mount();
    await startSend(hook);
    await read(text('a', 'aa11'));
    await read(text('b', 'bb22'), text('c', 'cc33'));
    expect(fedHex()).toEqual(['aa11', 'bb22cc33']);
  });

  it('ignores the boolean end frame and [DONE] without re-feeding', async () => {
    const hook = await mount();
    const { finished } = await startSend(hook);
    await read(text('a', 'aa11'));
    await act(async () => {
      const stream = streams.at(-1)!;
      stream.pushRaw('data: {"code":0,"data":true}\n\ndata: [DONE]\n\n');
      stream.close();
      await finished;
    });
    expect(fedHex()).toEqual(['aa11']);
    expect(hook.result.current.derivedMessages.at(-1)?.content).toBe('a');
  });
});

describe('useSendMessageWithSse before the player is ready (RC-292)', () => {
  it('15: feeds segments that arrived before init once, in order, then the next', async () => {
    let open: () => void = () => undefined;
    mockInit.gate = new Promise<void>((resolve) => {
      open = resolve;
    });
    const hook = await mount();
    await startSend(hook);
    await read(text('a', 'aa11'));
    await read(text('b', 'bb22'));
    expect(fedHex()).toEqual([]);
    await act(async () => {
      open();
      await settle();
    });
    expect(fedHex()).toEqual(['aa11bb22']);
    await read(text('c', 'cc33'));
    expect(fedHex()).toEqual(['aa11bb22', 'cc33']);
  });

  it('15b: feeds a joined payload of one render that arrived before init once', async () => {
    let open: () => void = () => undefined;
    mockInit.gate = new Promise<void>((resolve) => {
      open = resolve;
    });
    const hook = await mount();
    await startSend(hook);
    await read(text('a', 'aa11'), text('b', 'bb22'));
    await read(text('c', 'cc33'));
    expect(fedHex()).toEqual([]);
    await act(async () => {
      open();
      await settle();
    });
    expect(fedHex()).toEqual(['aa11bb22cc33']);
  });
});
