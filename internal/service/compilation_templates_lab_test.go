package service

import "testing"

func TestLabBuiltinTemplatesListTimeline(t *testing.T) {
	t.Chdir("../..")
	templates, err := loadBuiltinTemplates()
	if err != nil {
		t.Fatal(err)
	}
	for _, template := range templates {
		if template.Kind == "timeline" {
			return
		}
	}
	t.Errorf("builtin palette has no timeline template")
}
