// Package forkprofile is the one entry upstream paths use to ask whether
// datasets carry a fork profile. With fork mode off (forkmode.Enabled) every
// shape answers "none" without a database call: the startup check
// (dao.CheckForkProfiles) guarantees no profile row exists then. With fork
// mode on each runs the fork-profile query it wraps, unchanged.
package forkprofile

import (
	"context"
	"errors"
	"fmt"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"

	"gorm.io/gorm"
)

// Scope classifies a retrieval's datasets: none, all or some carry a fork
// profile (dao.ForkProfileDAO.Classify). Off fork mode it is dao.ForkNone.
func Scope(ctx context.Context, db *gorm.DB, kbIDs []string) (dao.ForkScope, error) {
	if !forkmode.Enabled() {
		return dao.ForkNone, nil
	}
	return dao.NewForkProfileDAO().Classify(ctx, db, kbIDs)
}

// RefuseMixed is the save-time form of the retrieval entries' mixed-set
// refusal: dao.ErrForkMixedRetrieval when Scope classifies the datasets as
// dao.ForkMixed, so a dialog or a search app never stores a set its question
// path refuses. No ids, and every id off fork mode, pass.
func RefuseMixed(ctx context.Context, db *gorm.DB, kbIDs []string) error {
	scope, err := Scope(ctx, db, kbIDs)
	if err != nil {
		return err
	}
	if scope == dao.ForkMixed {
		return dao.ErrForkMixedRetrieval
	}
	return nil
}

// Of returns the dataset's fork profile, nil when it has none
// (dao.ForkProfileDAO.Get). Off fork mode it is nil.
func Of(ctx context.Context, db *gorm.DB, kbID string) (*entity.ForkDatasetProfile, error) {
	if !forkmode.Enabled() {
		return nil, nil
	}
	return dao.NewForkProfileDAO().Get(ctx, db, kbID)
}

// Config returns the dataset's profile marker and fork config; found is false
// when it has no fork profile (dao.ForkProfileDAO.ProfileConfig). Off fork
// mode found is false.
func Config(ctx context.Context, db *gorm.DB, kbID string) (profile string, config map[string]any, found bool, err error) {
	if !forkmode.Enabled() {
		return "", nil, false, nil
	}
	return dao.NewForkProfileDAO().ProfileConfig(ctx, db, kbID)
}

// Any reports whether any of the datasets carries a fork profile
// (dao.ForkProfileDAO.AnyForkProfile). Off fork mode it is false.
func Any(ctx context.Context, db *gorm.DB, kbIDs []string) (bool, error) {
	if !forkmode.Enabled() {
		return false, nil
	}
	return dao.NewForkProfileDAO().AnyForkProfile(ctx, db, kbIDs)
}

// Guard builds the dao.ForkGuard that answers refusal when any of the
// datasets carries a fork profile. The mode is read when the guard runs; off
// fork mode the guard admits without a read. A nil db means the process-wide
// DB.
func Guard(refusal error) dao.ForkGuard {
	return func(ctx context.Context, db *gorm.DB, kbIDs []string) error {
		if !forkmode.Enabled() {
			return nil
		}
		if db == nil {
			db = dao.DB
		}
		if db == nil {
			return errors.New("fork guard: no database")
		}
		fork, err := dao.NewForkProfileDAO().AnyForkProfile(ctx, db, kbIDs)
		if err != nil {
			return fmt.Errorf("fork guard: %w", err)
		}
		if fork {
			return refusal
		}
		return nil
	}
}
