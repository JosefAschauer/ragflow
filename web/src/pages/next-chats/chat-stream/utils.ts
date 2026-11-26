import { MessageType } from '@/constants/chat';
import { IAnswer, IMessage } from '@/interfaces/database/chat';
import { CompletionChunk } from '@/services/chat-completion-stream';
import { buildMessageUuid } from '@/utils/chat';
import { omit } from 'lodash';
import { PrologueMessageIdPrefix } from './constants';

/**
 * Coalesces a streamed chunk into the chunks buffered within one flush
 * interval. Fields merge newest-wins, except `audio_binary` (fork, RC-249):
 * each chunk's audio is its own spoken segment, hex-encoded the way the
 * backend already joins per-sentence audio, so the segments within one window
 * are concatenated in arrival order, and a chunk without audio (the final
 * carries `audio_binary: null`) never erases a buffered segment. The buffer
 * resets on each flush, so a segment is handed to the player exactly once.
 */
export function mergePendingChunk(
  pending: CompletionChunk | undefined,
  chunk: CompletionChunk,
): CompletionChunk {
  if (!pending) return chunk;
  const audio = (pending.audio_binary || '') + (chunk.audio_binary || '');
  return audio
    ? { ...pending, ...chunk, audio_binary: audio }
    : { ...pending, ...chunk };
}

/** Builds the assistant message that replaces the trailing placeholder. */
export function buildAssistantMessageFromAnswer(answer: IAnswer): IMessage {
  return {
    role: MessageType.Assistant,
    content: answer.answer,
    reference: answer.reference,
    id: buildMessageUuid({ id: answer.id, role: MessageType.Assistant }),
    prompt: answer.prompt,
    audio_binary: answer.audio_binary,
    ...omit(answer, 'reference'),
  } as IMessage;
}

/**
 * Builds the user question plus the empty assistant placeholder that the
 * streamed answer will progressively fill in.
 */
export function buildQuestionAndPlaceholder(message: IMessage): IMessage[] {
  return [
    {
      ...message,
      id: buildMessageUuid(message),
      awaitingServerId: true,
    },
    {
      role: MessageType.Assistant,
      content: '',
      conversationId: message.conversationId,
      id: buildMessageUuid({ ...message, role: MessageType.Assistant }),
    } as IMessage,
  ];
}

/**
 * Server messages don't carry the locally uploaded `File` instances. Re-attach
 * them by message id so attachments survive a server refresh.
 */
export function mergeLocalFiles(
  serverMessages: IMessage[],
  localMessages: IMessage[],
): IMessage[] {
  const filesMap = new Map(
    localMessages.filter((x) => x.files?.length).map((x) => [x.id, x.files]),
  );

  if (filesMap.size === 0) {
    return serverMessages;
  }

  return serverMessages.map((x) => ({
    ...x,
    files: filesMap.get(x.id) ?? x.files,
  }));
}

export function buildPrologueMessageId(conversationId: string) {
  return `${PrologueMessageIdPrefix}${conversationId}`;
}
