package qdrant

// SameLexicalFieldSet exposes the search gate's field-set check to the external
// test package, which can import internal/service/nlp without a cycle.
var SameLexicalFieldSet = sameLexicalFieldSet
