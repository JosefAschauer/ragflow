//go:build !linux

package visioncanonical

import "os/exec"

// Fail closed on platforms without the lab's process-group cleanup guarantee.
func configureProcess(cmd *exec.Cmd) error { return ErrConfig }
func cleanupProcess(cmd *exec.Cmd)         {}
