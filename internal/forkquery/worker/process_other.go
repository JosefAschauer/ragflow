//go:build !linux

package worker

import "os/exec"

func setProcessGroup(*exec.Cmd) {}

func killGroup(cmd *exec.Cmd) {
	if cmd.Process != nil {
		_ = cmd.Process.Kill()
	}
}

// waitExited cannot wait without reaping here: false, the caller reaps.
func waitExited(int) bool { return false }
