/**
 * Fork pins (RC-275): the chat stream hands each flush's audio to the message
 * once, and useSpeech feeds the player once per flush that carries audio, even
 * when two consecutive flushes carry the same audio string. A message without
 * a flush id keeps the legacy string-change rule.
 *
 * Lab pins (RC-292): a flush that arrives before the player is ready waits and
 * is fed once the player's init() resolved; a remounted row feeds a flush no
 * instance played (only while the row is streaming) and skips one an earlier
 * instance played; an unmounted row's player is destroyed.
 *
 * The fed-flush record is module-wide and Jest isolates modules per file only,
 * so every cell uses flush ids no other cell uses.
 */
import { act, renderHook } from '@testing-library/react';
import { StrictMode } from 'react';
import { useSpeech } from '../hooks';

type MockPlayer = {
  init: jest.Mock;
  feed: jest.Mock;
  destroy: jest.Mock;
  pause: jest.Mock;
  feedWithResponse: jest.Mock;
  resolveInit: () => void;
};

const mockPlayers: MockPlayer[] = [];
const mockFeed = jest.fn();
const mockState = { autoInit: true, feedThrows: false };

jest.mock('openai-speech-stream-player', () => ({
  SpeechPlayer: jest.fn().mockImplementation(() => {
    let resolve: () => void = () => undefined;
    const initDone = new Promise<void>((r) => {
      resolve = r;
    });
    const player: MockPlayer = {
      init: jest.fn(() => {
        if (mockState.autoInit) resolve();
        return initDone;
      }),
      feed: jest.fn((units: Uint8Array) => {
        if (mockState.feedThrows) throw new Error('feed failed');
        mockFeed(Array.from(units));
      }),
      destroy: jest.fn(),
      pause: jest.fn(),
      feedWithResponse: jest.fn(async () => {
        throw new Error('SpeechPlayer has been destroyed.');
      }),
      resolveInit: () => resolve(),
    };
    mockPlayers.push(player);
    return player;
  }),
}));

const mockRead = jest.fn();

jest.mock('@/hooks/logic-hooks', () => ({
  useSpeechWithSse: () => ({ read: mockRead }),
}));

jest.mock('@/hooks/use-chat-request', () => ({
  useDeleteMessage: () => ({ deleteMessage: jest.fn(), loading: false }),
  useFeedback: () => ({ feedback: jest.fn(), loading: false }),
}));

type Props = { audioBinary?: string; audioSeq?: number; streaming?: boolean };

function mount(initialProps: Props = {}) {
  return renderHook(
    (props: Props) =>
      useSpeech('text', props.audioBinary, props.audioSeq, props.streaming),
    { initialProps },
  );
}

const settle = () => act(async () => undefined);

// Mounts without audio and waits for the player's init.
async function mountReady() {
  const hook = mount();
  await settle();
  return hook;
}

async function resolveAll() {
  await act(async () => {
    mockPlayers.forEach((player) => player.resolveInit());
  });
}

beforeAll(() => {
  (globalThis as any).MediaSource = { isTypeSupported: () => true };
});

beforeEach(() => {
  mockFeed.mockClear();
  mockPlayers.length = 0;
  mockState.autoInit = true;
  mockState.feedThrows = false;
});

describe('useSpeech feeds once per stream flush (RC-275)', () => {
  it('feeds the same audio twice when two flushes carry it', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11', audioSeq: 101 });
    rerender({ audioBinary: 'aa11', audioSeq: 102 });
    expect(mockFeed).toHaveBeenCalledTimes(2);
  });

  it('does not feed again on a re-render of the same flush', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11', audioSeq: 103 });
    rerender({ audioBinary: 'aa11', audioSeq: 103 });
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('feeds nothing for a new flush without audio', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: undefined, audioSeq: 104 });
    rerender({ audioBinary: '', audioSeq: 105 });
    expect(mockFeed).not.toHaveBeenCalled();
  });

  it('keeps the string-change rule for a message without a flush id', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11' });
    rerender({ audioBinary: 'aa11' });
    rerender({ audioBinary: 'bb22' });
    expect(mockFeed).toHaveBeenCalledTimes(2);
  });

  it('does not feed a hydrated copy of audio present at mount when not streaming', async () => {
    const { rerender } = mount({ audioBinary: 'aa11', audioSeq: 106 });
    await settle();
    rerender({ audioBinary: 'aa11' });
    expect(mockFeed).not.toHaveBeenCalled();
  });

  it('does not replay when a hydrated copy drops the flush id', async () => {
    const { rerender } = await mountReady();
    rerender({ audioBinary: 'aa11', audioSeq: 107 });
    rerender({ audioBinary: 'aa11' });
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });
});

describe('useSpeech feeds a flush once the player is ready (RC-292)', () => {
  it('1: feeds a flush present at a streaming mount after init resolves', async () => {
    mockState.autoInit = false;
    mount({ audioBinary: 'aa11', audioSeq: 201, streaming: true });
    await settle();
    expect(mockFeed).not.toHaveBeenCalled();
    await resolveAll();
    expect(mockFeed).toHaveBeenCalledTimes(1);
    expect(mockFeed).toHaveBeenCalledWith([0xaa, 0x11]);
  });

  it('2: queues a flush that arrives before init resolves', async () => {
    mockState.autoInit = false;
    const { rerender } = mount();
    await settle();
    rerender({ audioBinary: 'bb22', audioSeq: 202 });
    expect(mockFeed).not.toHaveBeenCalled();
    await resolveAll();
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('3: drains queued flushes, same string included, as one ordered feed', async () => {
    mockState.autoInit = false;
    const { rerender } = mount();
    await settle();
    rerender({ audioBinary: 'aa11', audioSeq: 203 });
    rerender({ audioBinary: 'aa11', audioSeq: 204 });
    rerender({ audioBinary: 'cc33', audioSeq: 205 });
    await resolveAll();
    expect(mockFeed).toHaveBeenCalledTimes(1);
    expect(mockFeed).toHaveBeenCalledWith([0xaa, 0x11, 0xaa, 0x11, 0xcc, 0x33]);
  });

  it('4: a streaming remount skips a flush an earlier instance fed', async () => {
    const first = await mountReady();
    first.rerender({ audioBinary: 'aa11', audioSeq: 206, streaming: true });
    expect(mockFeed).toHaveBeenCalledTimes(1);
    first.unmount();
    mount({ audioBinary: 'aa11', audioSeq: 206, streaming: true });
    await settle();
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('5: a streaming remount feeds a flush the unmounted instance never fed', async () => {
    mockState.autoInit = false;
    const first = mount({
      audioBinary: 'aa11',
      audioSeq: 207,
      streaming: true,
    });
    await settle();
    first.unmount();
    mockState.autoInit = true;
    mount({ audioBinary: 'aa11', audioSeq: 207, streaming: true });
    await settle();
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('6: an unmounted instance whose init resolves late neither feeds nor records', async () => {
    mockState.autoInit = false;
    const first = mount({
      audioBinary: 'aa11',
      audioSeq: 208,
      streaming: true,
    });
    await settle();
    first.unmount();
    await resolveAll();
    expect(mockFeed).not.toHaveBeenCalled();
    mockState.autoInit = true;
    mount({ audioBinary: 'aa11', audioSeq: 208, streaming: true });
    await settle();
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('7: a mount after the stream ended does not play an unfed flush', async () => {
    mount({ audioBinary: 'aa11', audioSeq: 209, streaming: false });
    await settle();
    expect(mockFeed).not.toHaveBeenCalled();
  });

  it('8: a mounted row feeds a final flush that arrives with the stream end', async () => {
    const { rerender } = mount({ streaming: true });
    await settle();
    rerender({ audioBinary: 'aa11', audioSeq: 210, streaming: false });
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('9: a history message mounted with audio and no id is not fed', async () => {
    mockState.autoInit = false;
    mount({ audioBinary: 'aa11', streaming: true });
    await settle();
    await resolveAll();
    expect(mockFeed).not.toHaveBeenCalled();
  });

  it('11: StrictMode feeds a flush present at a streaming mount once', async () => {
    renderHook(() => useSpeech('text', 'aa11', 211, true), {
      wrapper: StrictMode,
    });
    await settle();
    expect(mockFeed).toHaveBeenCalledTimes(1);
    expect(mockFeed).toHaveBeenCalledWith([0xaa, 0x11]);
  });

  it('11c: StrictMode does not play an unfed flush present at a mount that is not streaming', async () => {
    renderHook(() => useSpeech('text', 'aa11', 215, false), {
      wrapper: StrictMode,
    });
    await settle();
    expect(mockFeed).not.toHaveBeenCalled();
  });

  it('12: a feed that throws is not recorded, so a streaming remount feeds it', async () => {
    mockState.feedThrows = true;
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    const first = await mountReady();
    first.rerender({ audioBinary: 'aa11', audioSeq: 212, streaming: true });
    first.unmount();
    mockState.feedThrows = false;
    mount({ audioBinary: 'aa11', audioSeq: 212, streaming: true });
    await settle();
    expect(mockFeed).toHaveBeenCalledTimes(1);
    warn.mockRestore();
  });

  it('13: an id-less copy of a queued flush is not fed again', async () => {
    mockState.autoInit = false;
    const { rerender } = mount();
    await settle();
    rerender({ audioBinary: 'aa11', audioSeq: 213 });
    rerender({ audioBinary: 'aa11' });
    await resolveAll();
    expect(mockFeed).toHaveBeenCalledTimes(1);
  });

  it('16: unmounting destroys the player', async () => {
    const first = await mountReady();
    const player = mockPlayers[0];
    first.unmount();
    expect(player.destroy).toHaveBeenCalledTimes(1);
  });

  it('17: unmounting before the player opened does not throw', async () => {
    mockState.autoInit = false;
    const first = mount();
    await settle();
    mockPlayers[0].destroy.mockImplementation(() => {
      throw new Error('not opened');
    });
    expect(() => first.unmount()).not.toThrow();
  });

  it('18: read-aloud that resolves after unmount does not leave a rejection', async () => {
    let respond: (value: object) => void = () => undefined;
    mockRead.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          respond = resolve;
        }),
    );
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    const first = await mountReady();
    act(() => {
      first.result.current.handleRead();
    });
    first.unmount();
    await act(async () => {
      respond({});
    });
    expect(warn).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'SpeechPlayer has been destroyed.' }),
    );
    warn.mockRestore();
  });
});
