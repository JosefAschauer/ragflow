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

import {
  AudioExtensions,
  ExceptiveType,
  HtmlExtensions,
  VideoExtensions,
} from '@/constants/common';
import { supportsAdditionalSourceLocate } from '@/ee/utils/source-locate-private';

/**
 * Open a cited document that the locate drawer does not handle: a web page
 * document at its own url, anything else with a url in the document viewer,
 * and an uploaded html/htm file (no url) in the viewer too, which renders it.
 * Anything else without a url has nowhere to open.
 */
export const openCitedDocument = (
  documentId: string,
  fileExtension: string,
  documentUrl?: string,
) => {
  if (!documentUrl && !HtmlExtensions.includes(fileExtension.toLowerCase())) {
    return;
  }
  // Web page documents carry their own url; opening the internal /document
  // route for them lands on an empty page.
  if (documentUrl && /^https?:\/\//i.test(documentUrl)) {
    window.open(documentUrl, '_blank', 'noopener,noreferrer');
    return;
  }
  window.open(
    `/document/${documentId}?ext=${fileExtension}&resource=document`,
    '_blank',
  );
};

/** True when the citation should open the in-app preview locate drawer. */
export const supportsSourceLocate = (ext?: string) => {
  // The locate drawer has no HTML previewer; such citations open the
  // document viewer, which renders the page itself.
  const filteredExceptiveType = ExceptiveType.filter(
    (item) => !HtmlExtensions.includes(item),
  );

  return (
    supportsAdditionalSourceLocate(ext) ||
    (!!ext &&
      (
        [
          ...filteredExceptiveType,
          ...AudioExtensions,
          ...VideoExtensions,
        ] as readonly string[]
      ).includes(ext.toLowerCase()))
  );
};
