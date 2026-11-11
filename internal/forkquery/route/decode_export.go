package route

import "ragflow/internal/pyvalue"

// DecodeBody is the fork's get_request_json over a request body (decodeBody's
// rules) for the other fork routes the lab serves (WP9 U9): the body, or the
// response the fork answers for a body it cannot read (an exception inside the
// route's try renders as server_error_response; a lab refusal by name).
func DecodeBody(contentType string, body []byte) (*pyvalue.Dict, *Response) {
	payload, err := decodeBody(contentType, body)
	if err != nil {
		resp := errorAnswer(err)
		return nil, &resp
	}
	return payload, nil
}
