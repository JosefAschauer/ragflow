/**
 * RC-275 seam cell (ported from the fork): the flush id travels from the
 * stream driver through the real store onto the assistant message (the prop
 * useSpeech keys on). The lab request sends only the question, so the fork's
 * request-strip cell has no target here; the multi-chat strip is pinned in
 * use-send-single-message-audio-seq.test.tsx.
 */
import { MessageType } from '@/constants/chat';
import { IMessage } from '@/interfaces/database/chat';
import { runChatCompletionStream } from '../run-stream';
import { useChatStreamStore } from '../store';

let mockSteps: { at: number; chunk: Record<string, any> }[] = [];
let mockNow = 0;

jest.mock('@/services/chat-completion-stream', () => ({
  ...jest.requireActual('@/services/chat-completion-stream'),
  requestChatCompletionStream: jest.fn(async () => ({
    clone: () => ({}),
    status: 200,
  })),
  readJsonSafely: jest.fn(async () => undefined),
  parseCompletionEventStream: jest.fn(async function* () {
    for (const step of mockSteps) {
      mockNow = step.at;
      yield step.chunk;
    }
  }),
}));

beforeEach(() => {
  mockNow = 0;
  jest.spyOn(Date, 'now').mockImplementation(() => mockNow);
});

afterEach(() => {
  jest.restoreAllMocks();
});

it('puts each audio flush id on the assistant message in the store', async () => {
  const store = useChatStreamStore.getState();
  store.appendQuestion('seam-1', {
    role: MessageType.User,
    content: 'q',
    id: 'u1',
  } as IMessage);
  // One entry per assistant message object the store writes (one per flush).
  const seen: IMessage[] = [];
  const unsubscribe = useChatStreamStore.subscribe((state) => {
    const last = state.sessions['seam-1']?.messages.at(-1);
    if (
      last?.role === MessageType.Assistant &&
      last.content &&
      seen.at(-1) !== last
    ) {
      seen.push(last);
    }
  });
  mockSteps = [
    { at: 1000, chunk: { answer: 'a', audio_binary: 'aa11', final: false } },
    { at: 2000, chunk: { answer: 'b', audio_binary: 'aa11', final: false } },
    { at: 3000, chunk: { answer: 'c', audio_binary: null, final: true } },
  ];
  await runChatCompletionStream({ conversationId: 'seam-1', question: 'q' });
  unsubscribe();

  expect(seen.map((m) => m.audio_binary)).toEqual(['aa11', 'aa11', null]);
  const [first, second, third] = seen.map((m) => m.audioSeq);
  expect(typeof first).toBe('number');
  expect(second).toBeGreaterThan(first as number);
  expect(third).toBeUndefined();
});
