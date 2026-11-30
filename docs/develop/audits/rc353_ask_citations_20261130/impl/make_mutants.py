"""Write one mutated copy per mutant; print a TSV manifest: id, relpath, copy, run-regex."""
import os
import sys

ROOT = "/home/jo/rf/ragflow_go-rc353"
OUT = os.path.dirname(os.path.abspath(__file__))

C = "internal/service/citation.go"
T = "internal/service/citation_text.go"
E = "internal/service/ask_embedding.go"
A = "internal/service/ask_service.go"
P = "internal/service/chat_pipeline.go"
K = "internal/service/kb_prompt.go"
R = "internal/service/nlp/reranker.go"

INS_TOKENS = "func InsertCitations(ctx context.Context, scorer citationScorer, answer string, citationTexts []string, embedder Embedder, chunkVectors [][]float64, tkWeight, vtWeight float64) (string, []int) {\n\tif len(citationTexts) == 0 {\n\t\treturn answer, nil\n\t}\n"

MUTANTS = [
    ("M1", C, "[^\\|][；。？!！،؛؟۔\\n]|", "[^\\|][；。？!！,؛؟.\\n]|", "TestSplitAnswerMatchesFork"),
    ("M2", C, "if citationSplitPrefixRE.MatchString(pieces[i]) {", "if citationSplitRE.MatchString(pieces[i]) {", "TestSplitAnswerMatchesFork"),
    ("M3", C, "if utf8.RuneCountInString(p) >= minCitationPieceRunes {", "if len(strings.TrimSpace(p)) >= minCitationPieceRunes {", "TestSplitAnswerMatchesFork"),
    ("M4", C, 'pieces = append(pieces, strings.Join(parts[st:i], "")+"\\n")', 'pieces = append(pieces, strings.Join(parts[st:i], ""))', "TestSplitAnswerMatchesFork|TestAskAdoptsTheRebuiltText"),
    ("M5", C, "if len(parts) >= 3 {", "if len(parts) >= 5 {", "TestSplitAnswerMatchesFork"),
    ("M6", C, "_, size := utf8.DecodeRuneInString(pieces[i])", "size := 1", "TestSplitAnswerMatchesFork"),
    ("M7", C, "if c < 0 || c >= chunkCount || seen[c] {", "if c < 0 || c >= chunkCount {", "TestApplyCitationsCitesEachChunkOnce"),
    ("M8", C, INS_TOKENS, INS_TOKENS + "\tif embedder == nil {\n\t\treturn answer, nil\n\t}\n", "TestInsertCitationsCitesOnTokensWithoutVectors|TestAskCitesTheQuotedChunk"),
    ("M9", C, "chunkTokens, tkWeight, vtWeight, scorer.qb", "chunkTokens, vtWeight, tkWeight, scorer.qb", "TestInsertCitationsWeightsPickTheWinner"),
    ("M11", C, "pieceVecs := encodeCitationPieces(ctx, embedder, scored)\n", "pieceVecs := encodeCitationPieces(ctx, embedder, scored)\n\tif embedder != nil && pieceVecs == nil {\n\t\treturn answer, nil\n\t}\n", "TestInsertCitationsEncodeFailureScoresTokens"),
    ("M12", C, "if len(vecs) != len(pieces) {", "if len(vecs) != len(pieces) && false {", "TestInsertCitationsEncodeFailureScoresTokens"),
    ("M13", C, "if !scorer.qb.WeighsTerms() || scorer.tokenize == nil {", "if scorer.qb == nil || scorer.tokenize == nil {", "TestInsertCitationsScoringUnavailable"),
    ("M14", C, "if !scorer.qb.WeighsTerms() || scorer.tokenize == nil {", "if scorer.tokenize == nil {", "TestInsertCitationsScoringUnavailable"),
    ("M15", C, "\ttokenized, err := c.tokenize(c.qb.RmWWW(text))\n\tif err != nil {\n\t\treturn nil, err\n\t}", "\ttokenized, err := c.tokenize(c.qb.RmWWW(text))\n\tif err != nil {\n\t\treturn nil, nil\n\t}", "TestInsertCitationsScoringUnavailable"),
    ("M16", C, INS_TOKENS, INS_TOKENS.replace("\tif len(citationTexts) == 0 {\n\t\treturn answer, nil\n\t}\n", ""), "TestInsertCitationsNothingToScore"),
    ("M17", C, "\tif len(idx) == 0 {\n\t\treturn answer, nil\n\t}\n\tif !scorer", "\tif !scorer", "TestInsertCitationsNothingToScore"),
    ("M10", R, "\tif len(a) != len(b) {\n\t\treturn 0.0\n\t}\n", "\tif len(b) > len(a) {\n\t\tb = b[:len(a)]\n\t} else if len(a) > len(b) {\n\t\ta = a[:len(b)]\n\t}\n", "TestInsertCitationsDimensionMismatchScoresZero"),
    ("M18", T, "regexp.MustCompile(`[` + pySpace + `]*\\n[` + pySpace + `]*`)", "regexp.MustCompile(`\\s*\\n\\s*`)", "TestStripMarkupMatchesFork"),
    ("M19", T, "regexp.MustCompile(`</?([A-Za-z][A-Za-z0-9]*)(?:[^\\p{L}\\p{N}_>][^>]*)?>`)", "regexp.MustCompile(`</?([A-Za-z][A-Za-z0-9]*)\\b[^>]*>`)", "TestStripMarkupMatchesFork"),
    ("M20", T, "\tstripped = pyUnescape(stripped)", "\t_ = pyUnescape", "TestStripMarkupMatchesFork"),
    ("M21", T, "return strings.TrimFunc(stripped, isPySpace)", "return strings.TrimSpace(stripped)", "TestStripMarkupMatchesFork"),
    ("M22", T, '[]string{"content_with_weight", "content", "vision_expansion"}', '[]string{"content", "content_with_weight", "vision_expansion"}', "TestCitationTextForChunkMatchesFork"),
    ("M23", T, "\tltks, _ := chunk[\"content_ltks\"].(string)\n\treturn ltks", "\tltks, _ := chunk[\"content_ltks\"].(string)\n\treturn stripMarkup(ltks)", "TestCitationTextForChunkMatchesFork"),
    ("M24", E, "\tif len(ordered) == 0 {\n\t\tif len(datasetIDs) == 0 {", "\tif len(ordered) > 0 {\n\t\tordered = kbs\n\t}\n\tif len(ordered) == 0 {\n\t\tif len(datasetIDs) == 0 {", "TestBindAskEmbedding"),
    ("M25", E, "case len(tenantModelIDs) == 1:", "case len(tenantModelIDs) == 1 && false:", "TestBindAskEmbedding"),
    ("M26", E, "case len(tenantModelIDs) > 1:", "case len(tenantModelIDs) > 2:", "TestBindAskEmbedding"),
    ("M27", E, "\t\tif len(datasetIDs) == 0 {\n\t\t\treturn nil, errAskNoDataset", "\t\tif len(datasetIDs) == 1 {\n\t\t\treturn nil, errAskNoDataset", "TestBindAskEmbedding"),
    ("M28", E, 'if ref == "" {', 'if ref == "x" {', "TestBindAskEmbedding"),
    ("M29", E, "if len(names) > 1 {", "if len(names) > 2 {", "TestBindAskEmbedding"),
    ("M30", A, "if embedding, err = s.resolveEmbedding(ctx, datasetIDs); err != nil {", "if embedding, err = s.resolveEmbedding(ctx, datasetIDs); err != nil && false {", "TestAskRefusesTheBindingBeforeRetrieval|TestSearchBotAskRefusesMixedEmbeddingModels"),
    ("M31", A, "s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: err.Error()}, ctx)", "s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: \"**ERROR**: \" + err.Error()}, ctx)", "TestAskRefusesTheBindingBeforeRetrieval|TestSearchBotAskRefusesMixedEmbeddingModels"),
    ("M32", A, '"chunks":   ChunksFormat(keptChunks),', '"chunks":   ChunksFormat(chunks),', "TestAskCitesOnlyKeptChunks"),
    ("M33", A, "visible, cited = s.insertCitations(ctx, embedding, datasetIDs, visible, keptRaw)", "_ = keptRaw\n\t\tvisible, cited = s.insertCitations(ctx, embedding, datasetIDs, visible, raw)", "TestAskCitesOnlyKeptChunks"),
    ("M34", A, "keptRaw, keptChunks := raw[:kept], chunks[:kept]", "keptRaw, keptChunks := result.Chunks[:kept], chunks[:kept]", "TestAskNilChunkKeepsPositions"),
    ("M35", A, "visible, cited = s.insertCitations(ctx, embedding, datasetIDs, visible, keptRaw)", "if d, c := s.insertCitations(ctx, embedding, datasetIDs, visible, keptRaw); len(c) > 0 {\n\t\t\tvisible, cited = d, c\n\t\t}", "TestAskAdoptsTheRebuiltText"),
    ("M36", A, '"doc_aggs": citedDocAggs(result.DocAggs, keptChunks, cited),', '"doc_aggs": append(result.DocAggs[:0:0], result.DocAggs[len(cited)*0:]...),', "TestAskCitesTheQuotedChunk"),
    ("M37", A, "\tif len(out) == 0 {\n\t\treturn aggs\n\t}\n\treturn out", "\treturn out", "TestCitedDocAggs|TestAskCitesOnlyKeptChunks"),
    ("M38", A, "lower := strings.ToLower(visible)", "lower := visible", "TestAskAppendsTheAPIKeyHint"),
    ("M39", A, "\t\tif len(chunkVector(ck)) > 0 {\n\t\t\tembedder = s.hydrateChunkVectors", "\t\tif true || len(chunkVector(ck)) > 0 {\n\t\t\tembedder = s.hydrateChunkVectors", "TestAskCitesTheQuotedChunk"),
    ("M40", A, "\t\tif len(chunkVector(ck)) > 0 {\n\t\t\tembedder = s.hydrateChunkVectors", "\t\tif vectorHasSignal(chunkVector(ck)) {\n\t\t\tembedder = s.hydrateChunkVectors", "TestAskHydratesWhenAChunkCarriesAVector"),
    ("M41", A, "embedding.TenantIDs, datasetIDs, len(probe[0]), s.docEngine)", "embedding.TenantIDs, datasetIDs, 0, s.docEngine)", "TestAskHydratesWhenAChunkCarriesAVector"),
    ("M42", A, "embedding.TenantIDs, datasetIDs, len(probe[0]), s.docEngine)", "embedding.TenantIDs, nil, len(probe[0]), s.docEngine)", "TestAskHydratesWhenAChunkCarriesAVector"),
    ("M43", A, "\t\t\tembedder = s.hydrateChunkVectors(ctx, embedding, datasetIDs, kept)\n\t\t\tbreak", "\t\t\tif embedder = s.hydrateChunkVectors(ctx, embedding, datasetIDs, kept); embedder == nil {\n\t\t\t\treturn answer, nil\n\t\t\t}\n\t\t\tbreak", "TestAskModelFailureScoresTokens"),
    ("M44", A, "embedder, vectors, askCitationTokenWeight, askCitationVectorWeight)", "embedder, vectors, askCitationVectorWeight, askCitationTokenWeight)", "TestAskScoresAtTheForkWeights"),
    ("M45", P, "\t\t\t\tembedder := &embeddingModelEmbedder{embModel: embModel}\n\t\t\t\tif decorated, cited := InsertCitations(", "\t\t\t\tembedder := &embeddingModelEmbedder{embModel: embModel}\n\t\t\t\tif decorated, cited := InsertCitations(", "TestChatCitesWithoutChunkVectors"),
    ("M46", P, "HydrateChunkVectors(ctx, kbinfos, tenantIDs, kbIDs, dim, s.vectorEngine)", "HydrateChunkVectors(ctx, kbinfos, tenantIDs, nil, dim, s.vectorEngine)", "TestChatVectorReadNamesTheDatasets"),
    ("M47", P, "ans, texts, embedder, chunkVectors, 1-vectorSimilarityWeight, vectorSimilarityWeight)", "ans, texts, embedder, chunkVectors, 0.7, 0.3)", "TestChatCitationWeightsFollowTheChat"),
    ("M48", P, "chunkVectors, 1-vectorSimilarityWeight, vectorSimilarityWeight); len(cited) > 0 {\n\t\t\t\t\tans = decorated", "chunkVectors, 1-vectorSimilarityWeight, vectorSimilarityWeight); true {\n\t\t\t\t\tans = decorated", "TestChatKeepsTheAnswerWhenNothingIsCited"),
    # M49/M50 pinned the engine skip, which r1 removed (review finding 2); M57 now pins its absence.
    ("M51", K, "\t\tused += tokens\n\t\tkept++\n", "\t\tused += tokens\n", "TestKbPrompt_TokenLimit|TestKbPrompt_AllFit|TestAskCitesTheQuotedChunk"),
]

# M45 restores the old `dim > 0` gate around the chat InsertCitations call.
GATE_OLD = "\t\t\t\tembedder := &embeddingModelEmbedder{embModel: embModel}\n\t\t\t\tif decorated, cited := InsertCitations("
GATE_NEW = "\t\t\t\tembedder := &embeddingModelEmbedder{embModel: embModel}\n\t\t\t\tif firstChunkVectorDim(chunksRaw) <= 0 {\n\t\t\t\t\tembedder = nil\n\t\t\t\t\ttexts = nil\n\t\t\t\t}\n\t\t\t\tif decorated, cited := InsertCitations("

MT = "internal/service/citation_manual_test.go"
MUTANTS += [
    # M52: the real-token pin (manual tier) with the tokenizer bypassed.
    ("M52", C, "tokenized, err := c.tokenize(c.qb.RmWWW(text))", "tokenized, err := c.qb.RmWWW(text), error(nil)", "TestInsertCitationsRealTokensMatchFork"),
    ("M53", A, "\tif embedding != nil {\n\t\tvisible, cited = s.insertCitations", "\tif true {\n\t\tvisible, cited = s.insertCitations", "TestAskWithoutResolverInsertsNoMarkers"),
    # r1 fix round
    ("M55", E, "\t\tchecker := permission.NewDatabaseChecker(dao.DB)\n\t\tfor _, id := range datasetIDs {", "\t\tchecker := permission.NewDatabaseChecker(dao.DB)\n\t\tfor _, id := range datasetIDs[:0] {", "TestSearchBotAskRefusesADatasetTheCallerCannotUse"),
    ("M56", E, "\t\t\t\treturn nil, errAskRetrievalFailed\n", "\t\t\t\treturn nil, err\n", "TestSearchBotAskRefusesADatasetTheCallerCannotUse"),
    ("M57", P, "\tif docEngine == nil {\n\t\treturn 0, nil\n\t}\n\n\t// A vector counts", "\tif docEngine == nil {\n\t\treturn 0, nil\n\t}\n\tswitch engine.Type(docEngine) {\n\tcase engine.EngineInfinity, engine.EngineOceanBase, engine.EngineSereneDB:\n\t\treturn 0, nil\n\t}\n\n\t// A vector counts", "TestHydrateChunkVectorsReadsOnlyChunksWithoutSignal"),
    ("M58", P, "\tvar missing []string\n\tfor _, cm := range chunksRaw {\n\t\tif vectorHasSignal(chunkVector(cm)) {\n\t\t\tcontinue\n\t\t}\n", "\tvar missing []string\n\tfor _, cm := range chunksRaw {\n", "TestHydrateChunkVectorsReadsOnlyChunksWithoutSignal"),
    ("M59", T, "\t\tif pyDroppedCharRef(ref) {", "\t\tif false && pyDroppedCharRef(ref) {", "TestStripMarkupMatchesFork"),
    ("M60", T, "\tstripped = pyUnescape(stripped)", "\tstripped = html.UnescapeString(stripped)", "TestStripMarkupMatchesFork"),
    ("M61", A, "\t\tvectors[i] = chunkVector(ck)\n", "\t\tvectors[i] = nil\n", "TestAskCitesByTheHydratedVector"),
    ("M62", P, "HydrateChunkVectors(ctx, kbinfos, tenantIDs, kbIDs, dim, s.vectorEngine)", "HydrateChunkVectors(ctx, kbinfos, nil, kbIDs, dim, s.vectorEngine)", "TestChatCitesWithoutChunkVectors"),
]
HANDLER = {"M30", "M31", "M55", "M56"}
EXTRA = {"M52": "-e RAGFLOW_GO_TAGS=manual"}

for mid, rel, old, new, run in MUTANTS:
    if mid == "M45":
        new = GATE_NEW
    src = open(os.path.join(ROOT, rel), encoding="utf-8").read()
    n = src.count(old)
    if n != 1:
        sys.exit(f"{mid}: pattern count {n} in {rel}")
    path = os.path.join(OUT, f"{mid}_{os.path.basename(rel)}")
    open(path, "w", encoding="utf-8").write(src.replace(old, new))
    pkg = "./internal/service/"
    if mid in HANDLER:
        pkg = pkg + " ./internal/handler/"
    print(f"{mid}\t{rel}\t{path}\t{run}\t{pkg}\t{EXTRA.get(mid, '')}")
