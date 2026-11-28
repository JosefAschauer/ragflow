/**
 * RC-275/RC-281 pin: the multi-chat box sends its message history back to the
 * backend; the client-only flush id (`audioSeq`) never reaches the request,
 * whether the history comes from the caller or from the box's own messages.
 */
import { MessageType } from '@/constants/chat';
import { IMessage } from '@/interfaces/database/chat';
import { act, renderHook } from '@testing-library/react';
import { useSendSingleMessage } from '../use-send-single-message';

jest.mock('react-router', () => ({
  ...jest.requireActual('react-router'),
  useParams: () => ({ id: 'chat-1' }),
}));

jest.mock('@/hooks/use-chat-request', () => ({
  useGetChatSearchParams: () => ({ conversationId: 'conv-1' }),
}));

beforeAll(() => {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const web = require('node:stream/web');
  Object.assign(globalThis, {
    ReadableStream: globalThis.ReadableStream ?? web.ReadableStream,
    TextDecoderStream: globalThis.TextDecoderStream ?? web.TextDecoderStream,
  });
});

let bodies: any[];

beforeEach(() => {
  bodies = [];
  (globalThis as any).fetch = jest.fn(async (_url: string, init: any) => {
    bodies.push(JSON.parse(init.body));
    const body = new ReadableStream({
      start(c) {
        c.close();
      },
    });
    return { body, clone: () => ({ json: async () => ({ code: 0 }) }) };
  });
});

const assistant = {
  role: MessageType.Assistant,
  content: 'a',
  id: 'm1',
  audio_binary: 'aa11',
  audioSeq: 7,
} as IMessage;
const question = { role: MessageType.User, content: 'q', id: 'm2' } as IMessage;

function mount() {
  return renderHook(() =>
    useSendSingleMessage({
      controller: new AbortController(),
      value: '',
      setValue: jest.fn(),
      files: [],
      clearFiles: jest.fn(),
    } as any),
  );
}

const sentMessages = () => bodies.at(-1).messages;

it('strips the flush id from history passed by the caller', async () => {
  const { result } = mount();
  await act(async () => {
    await result.current.sendMessage({
      message: question,
      messages: [assistant],
    } as any);
  });
  expect(sentMessages()).toEqual([
    {
      role: MessageType.Assistant,
      content: 'a',
      id: 'm1',
      audio_binary: 'aa11',
    },
    question,
  ]);
});

it("strips the flush id from the box's own messages", async () => {
  const { result } = mount();
  act(() => {
    result.current.setDerivedMessages([assistant]);
  });
  await act(async () => {
    await result.current.sendMessage({ message: question } as any);
  });
  expect(sentMessages()).toEqual([
    {
      role: MessageType.Assistant,
      content: 'a',
      id: 'm1',
      audio_binary: 'aa11',
    },
    question,
  ]);
});
