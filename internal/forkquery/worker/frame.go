package worker

import (
	"encoding/binary"
	"errors"
	"fmt"
	"io"
)

// Frame bounds of every worker protocol (vision_sidecar/QUERY.md "Frames");
// MaxEventFrame bounds a streamed event frame (ANSWER.md "Frames").
const (
	MaxRequestFrame = 16 << 20
	MaxResultFrame  = 64 << 20
	MaxEventFrame   = 16 << 20
)

var errFrameSize = errors.New("worker: frame size out of bounds")

// writeFrame writes one frame: a 4-byte big-endian length and the body.
func writeFrame(w io.Writer, body []byte, limit int) error {
	if len(body) == 0 || len(body) > limit {
		return errFrameSize
	}
	frame := make([]byte, 4+len(body))
	binary.BigEndian.PutUint32(frame, uint32(len(body)))
	copy(frame[4:], body)
	_, err := w.Write(frame)
	return err
}

// readFrame reads one frame of at most limit bytes.
func readFrame(r io.Reader, limit int) ([]byte, error) {
	var header [4]byte
	if _, err := io.ReadFull(r, header[:]); err != nil {
		return nil, err
	}
	size := binary.BigEndian.Uint32(header[:])
	if size == 0 || uint64(size) > uint64(limit) {
		return nil, fmt.Errorf("%w: %d bytes", errFrameSize, size)
	}
	body := make([]byte, size)
	if _, err := io.ReadFull(r, body); err != nil {
		return nil, err
	}
	return body, nil
}
