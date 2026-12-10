/** One wiki page edit, as the Go dataset commit list answers it. */
export interface IWikiCommit {
  id: string;
  title: string;
  comments: string;
  user_id: string;
  create_time: number;
  create_date: string;
  user_nickname: string;
}

/** The page-edit commit detail: the commit plus its diff and saved content. */
export interface IWikiCommitDetail extends IWikiCommit {
  diff: string;
  content_after: string;
}

/** `data` of GET /api/v1/datasets/:dataset_id/commits?slug=<page_type>/<slug>. */
export interface IWikiCommitListResponse {
  total: number;
  page: number;
  page_size: number;
  commits: IWikiCommit[];
}
