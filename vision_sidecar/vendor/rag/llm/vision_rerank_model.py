#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

from __future__ import annotations

import logging
from typing import Any

import numpy as np

from rag.llm.vision_retrieval_model import Base as VisionRetrievalBase
from rag.llm.vision_retrieval_model import HuggingFaceVisionRetrieval
from rag.llm.vision_retrieval_model import RemoteVisionRetrieval


class Base(VisionRetrievalBase):
    def similarity(self, query: str, images: list[Any]):
        raise NotImplementedError("Please implement similarity method!")


class HuggingFaceVisionRerank(HuggingFaceVisionRetrieval, Base):
    _FACTORY_NAME = ["HuggingFace"]

    def similarity(self, query: str, images: list[Any]):
        if self.remote_runtime is not None:
            try:
                return self.remote_runtime.score_query_images(query, images)
            except Exception as exc:
                logging.warning("HuggingFace vision rerank /score failed for %s, falling back to MaxSim: %s", self.model_name, exc)
                return self.remote_runtime.score_query_images_via_maxsim(query, images)
        return self.score_query_images(query, images)


class RemoteVisionRerank(RemoteVisionRetrieval, Base):
    _FACTORY_NAME = ["VLLM", "OpenAI-API-Compatible"]

    def similarity(self, query: str, images: list[Any]):
        if not images:
            return np.array([], dtype=np.float32), 0
        try:
            return self.score_query_images_remote(query, images)
        except Exception as exc:
            logging.warning("Vision rerank /score failed for %s, falling back to MaxSim: %s", self.model_name, exc)
            return self.score_query_images(query, images)
