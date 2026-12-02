export type Topic = 'all' | 'crops' | 'fishing' | 'bundles' | 'gifts'
export type Method = 'bm25' | 'expanded'
export type Page = 'search' | 'compare' | 'evaluation'
export type Source = { name: string; source_type: string; url: string; license: string; revision_or_commit?: string; retrieved_at?: string; status?: string }
export type CorpusInfo = { document_count: number; categories: Record<string, number>; corpus_sha256: string | null; sources: Source[]; created_at: string | null; game_versions: string[] }
export type Health = { status: string; ready: boolean; error: string | null; engine: string; index_id: string | null; writes_enabled: boolean }
export type Document = { id: string; title: string; text: string; source_url: string; source_type: string; categories: string[]; license: string; revision_or_commit: string; retrieved_at: string; game_version: string | null }
export type Hit = Document & { rank: number; score: number; snippet: string }
export type QueryDetails = { original: string; normalized: string; retrieval_text: string; removed_question_terms: string[]; expanded_terms: { term: string; rule: string; source: string }[]; original_weight: number; expansion_weight: number; executed: string; lexicon_version: string }
export type SearchResponse = { query: string; method: Method; results: Hit[]; matched_count: number; page: number; page_size: number; page_count: number; elapsed_ms: number; query_details: QueryDetails; index_id: string }
export type CompareResponse = { query: string; bm25: SearchResponse; expanded: SearchResponse; index_id: string }
export type Question = { id: string; text: string; topic: string; split: string; origin: string; source_url?: string; reviewed: boolean; candidate_count: number }
export type Dataset = { id: string; name: string; version: number; status: string; origin: string; query_count: number; reviewed_queries: number; judgment_count: number; index_id: string | null; queries: Question[] }
export type CandidatePool = { query: Question; status: string; review: {reviewer: string} | null; candidates: (Document & { grade: number | null })[] }
export type Metric = { mrr: number | null; ndcg: number | null; query_count: number; no_relevant_queries: number; judged_at_k: number; retrieved_at_k: number }
export type QuestionRun = {
  mrr: number
  ndcg: number
  ranking: string[]
  hits?: Pick<Document, 'id' | 'title' | 'source_url'>[]
}
export type Evaluation = { id: string; status: string; created_at: string; finished_at?: string; cutoff: number; split: string; dataset_version: number; corpus_sha256: string; index_id: string; error?: string; methods?: Record<Method, Metric>; topics?: Record<string, Record<Method, Metric>>; questions?: {id: string; query: string; topic: string; methods: Record<Method, QuestionRun>}[]; judgment_policy?: string }
