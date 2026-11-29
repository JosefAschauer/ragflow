/*
 *  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
 *
 *  Licensed under the Apache License, Version 2.0 (the "License");
 *  you may not use this file except in compliance with the License.
 *  You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 *  Unless required by applicable law or agreed to in writing, software
 *  distributed under the License is distributed on an "AS IS" BASIS,
 *  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *  See the License for the specific language governing permissions and
 *  limitations under the License.
 */

import { useSetModalState } from '@/hooks/common-hooks';
import { IRemoveMessageById, useSpeechWithSse } from '@/hooks/logic-hooks';
import { useDeleteMessage, useFeedback } from '@/hooks/use-chat-request';
import { IFeedbackRequestBody } from '@/interfaces/request/chat';
import { hexStringToUint8Array } from '@/utils/common-util';
import { SpeechPlayer } from 'openai-speech-stream-player';
import { useCallback, useEffect, useRef, useState } from 'react';

export const useSendFeedback = (messageId: string) => {
  const { visible, hideModal, showModal } = useSetModalState();
  const { feedback, loading } = useFeedback();

  const onFeedbackOk = useCallback(
    async (params: IFeedbackRequestBody) => {
      const ret = await feedback({
        ...params,
        messageId: messageId,
      });

      if (ret === 0) {
        hideModal();
      }
    },
    [feedback, hideModal, messageId],
  );

  return {
    loading,
    onFeedbackOk,
    visible,
    hideModal,
    showModal,
  };
};

export const useRemoveMessage = (
  messageId: string,
  removeMessageById?: IRemoveMessageById['removeMessageById'],
) => {
  const { deleteMessage, loading } = useDeleteMessage();

  const onRemoveMessage = useCallback(async () => {
    if (messageId) {
      const code = await deleteMessage(messageId);
      if (code === 0) {
        removeMessageById?.(messageId);
      }
    }
  }, [deleteMessage, messageId, removeMessageById]);

  return { onRemoveMessage, loading };
};

// Flush ids handed to a ready player by any useSpeech instance (RC-292). A row
// remounts mid-stream (the placeholder id swap, a scroll back into view), so
// the record outlives the instance: a remount feeds a flush no instance has
// played and skips one that an earlier instance played. One integer per audio
// flush of the page session; a cap would let a played flush play again.
const fedFlushSeqs = new Set<number>();

type PendingFlush = { seq: number; units: Uint8Array };

function concatUnits(flushes: PendingFlush[]): Uint8Array {
  const out = new Uint8Array(
    flushes.reduce((size, flush) => size + flush.units.length, 0),
  );
  let offset = 0;
  for (const flush of flushes) {
    out.set(flush.units, offset);
    offset += flush.units.length;
  }
  return out;
}

export const useSpeech = (
  content: string,
  audioBinary?: string,
  audioSeq?: number,
  streaming = false,
) => {
  const ref = useRef<HTMLAudioElement>(null);
  const { read } = useSpeechWithSse();
  const player = useRef<SpeechPlayer>();
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  // The player accepts audio once its init() resolved (before that, feed
  // throws until the MediaSource opens). Flushes with an id that arrive
  // earlier wait in order and are drained as one feed: the AudioContext
  // fallback schedules each feed when its decode completes, so separate feeds
  // could play out of order.
  const ready = useRef(false);
  const pending = useRef<PendingFlush[]>([]);
  const previousBinary = useRef<string>();
  // The flush present at this instance's mount, and whether the row was then
  // streaming. Decided by the id, not by the first effect run: StrictMode
  // re-runs the effect with the mount props.
  const seqAtMount = useRef(audioSeq);
  const streamingAtMount = useRef(streaming);

  const feedNow = useCallback((units: Uint8Array, seqs: number[]) => {
    try {
      player.current?.feed(units);
      seqs.forEach((seq) => fedFlushSeqs.add(seq));
    } catch (error) {
      // Not recorded: a later streaming remount may feed it.
      console.warn(error);
    }
  }, []);

  const pause = useCallback(() => {
    player.current?.pause();
  }, []);

  const speech = useCallback(async () => {
    const response = await read({ text: content });
    if (response) {
      try {
        await player.current?.feedWithResponse(response);
      } catch (error) {
        // The row unmounted while the speech loaded: its player is destroyed.
        console.warn(error);
      }
    }
  }, [read, content]);

  const handleRead = useCallback(async () => {
    if (isPlaying) {
      setIsPlaying(false);
      pause();
    } else {
      setIsPlaying(true);
      speech();
    }
  }, [setIsPlaying, speech, isPlaying, pause]);

  // A flush with an id (RC-275) is due when no instance fed it and it is not
  // already queued here, and, if it was present at this instance's mount, only
  // while the row is streaming: a row remounted after its stream ended never
  // plays a stale fragment. A flush arriving by a prop change is due as
  // before, so a final flush committed with the stream's end still plays.
  // Without an id the string-change rule stays and nothing is queued, so a
  // history message mounted with audio does not autoplay and a hydrated copy
  // that drops the id never replays.
  useEffect(() => {
    const previous = previousBinary.current;
    previousBinary.current = audioBinary;
    if (!audioBinary) {
      return;
    }
    if (audioSeq === undefined) {
      if (audioBinary === previous) {
        return;
      }
      const units = hexStringToUint8Array(audioBinary);
      if (units) {
        feedNow(units, []);
      }
      return;
    }
    const due =
      !fedFlushSeqs.has(audioSeq) &&
      !pending.current.some((flush) => flush.seq === audioSeq) &&
      (audioSeq !== seqAtMount.current || streamingAtMount.current);
    if (!due) {
      return;
    }
    const units = hexStringToUint8Array(audioBinary);
    if (!units) {
      return;
    }
    if (ready.current) {
      feedNow(units, [audioSeq]);
    } else {
      pending.current.push({ seq: audioSeq, units });
    }
  }, [audioBinary, audioSeq, feedNow]);

  useEffect(() => {
    let cancelled = false;
    let instance: SpeechPlayer;
    try {
      instance = new SpeechPlayer({
        audio: ref.current!,
        onPlaying: () => {
          setIsPlaying(true);
        },
        onPause: () => {
          setIsPlaying(false);
        },
        onChunkEnd: () => {},
        mimeType: MediaSource.isTypeSupported('audio/mpeg')
          ? 'audio/mpeg'
          : 'audio/mp4; codecs="mp4a.40.2"', // https://stackoverflow.com/questions/64079424/cannot-replay-mp3-in-firefox-using-mediasource-even-though-it-works-in-chrome
      });
    } catch (error) {
      // No MediaSource at all (RC-347): no player, as before.
      console.warn(error);
      return;
    }
    player.current = instance;
    instance.init().then(() => {
      if (cancelled || player.current !== instance) {
        return;
      }
      ready.current = true;
      const queued = pending.current;
      pending.current = [];
      if (queued.length) {
        feedNow(
          concatUnits(queued),
          queued.map((flush) => flush.seq),
        );
      }
    });
    return () => {
      // Pending flushes stay for the next run (StrictMode re-runs this
      // effect). Without a rendered <audio> the player plays through a
      // detached Audio that an unmount does not pause; pause() alone is
      // undone by the player's updateend handler, so destroy it. destroy()
      // pauses first, then may throw: before the MediaSource opened, and after
      // it opened at its final sourceBuffer.abort() (library 1.0.9).
      cancelled = true;
      ready.current = false;
      try {
        instance.destroy();
      } catch {
        // Already paused and marked destroyed.
      }
    };
  }, [feedNow]);

  return { ref, handleRead, isPlaying };
};
