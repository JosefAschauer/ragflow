/**
 * Fork pins (RC-275): the chat stream hands each flush's audio to the message
 * once, and useSpeech feeds the player once per flush that carries audio, even
 * when two consecutive flushes carry the same audio string. A message without
 * a flush id keeps the legacy string-change rule.
 */
import { act, renderHook } from '@testing-library/react';
import { StrictMode } from 'react';
import { useSpeech } from '../hooks';

const mockFeed = jest.fn();

jest.mock('openai-speech-stream-player', () => ({
  SpeechPlayer: jest.fn().mockImplementation(() => ({
    init: jest.fn(async () => undefined),
    feed: mockFeed,
    pause: jest.fn(),
  })),
}));

jest.mock('@/hooks/logic-hooks', () => ({
  useSpeechWithSse: () => ({ read: jest.fn() }),
}));

jest.mock('@/hooks/use-chat-request', () => ({
  useDeleteMessage: () => ({ deleteMessage: jest.fn(), loading: false }),
  useFeedback: () => ({ feedback: jest.fn(), loading: false }),
}));

type Props = { audioBinary?: string; audioSeq?: number };

// The player is created after the first render (initialize runs in a later
// effect), so every cell mounts without audio and waits for init first.
async function mountReady() {
  const hook = renderHook(
    (props: Props) => useSpeech('text', props.audioBinary, props.audioSeq),
    { initialProps: {} as Props },
  );
  await act(async () => undefined);
  return hook;
}

beforeAll(() => {
  (globalThis as any).MediaSource = { isTypeSupported: () => true };
});

beforeEach(() => {
  mockFeed.mockClear();
});

describe('useSpeech feeds once per stream flush (RC-275)', () => {
  it('feeds the same audio twice when two flushes carry it', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11', audioSeq: 1 });
    rerender({ audioBinary: 'aa11', audioSeq: 2 });
    expect(mockFeed).toHaveBeenCalledTimes(2);
  });

  it('does not feed again on a re-render of the same flush', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11', audioSeq: 1 });
    rerender({ audioBinary: 'aa11', audioSeq: 1 });
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('feeds nothing for a new flush without audio', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: undefined, audioSeq: 3 });
    rerender({ audioBinary: '', audioSeq: 4 });
    expect(mockFeed).not.toHaveBeenCalled();
  });

  it('keeps the string-change rule for a message without a flush id', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11' });
    rerender({ audioBinary: 'aa11' });
    rerender({ audioBinary: 'bb22' });
    expect(mockFeed).toHaveBeenCalledTimes(2);
  });

  it('feeds audio present at mount once when StrictMode re-runs the effects', async () => {
    renderHook(() => useSpeech('text', 'aa11', 1), { wrapper: StrictMode });
    await act(async () => undefined);
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('does not feed a hydrated copy of audio that arrived before the player', async () => {
    const { rerender } = renderHook(
      (props: Props) => useSpeech('text', props.audioBinary, props.audioSeq),
      { initialProps: { audioBinary: 'aa11', audioSeq: 6 } as Props },
    );
    await act(async () => undefined);
    rerender({ audioBinary: 'aa11' });
    expect(mockFeed).not.toHaveBeenCalled();
  });

  it('does not replay when a hydrated copy drops the flush id', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11', audioSeq: 5 });
    rerender({ audioBinary: 'aa11' });
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });
});
