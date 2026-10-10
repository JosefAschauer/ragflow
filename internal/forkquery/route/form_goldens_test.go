package route

import (
	"encoding/base64"
	"encoding/json"
	"os"
	"reflect"
	"testing"
)

// formGoldens are Quart/werkzeug's own answers (vision_sidecar/harness/
// gen_form_goldens.py, CPython 3.13 with the production venv's versions).
type formGoldens struct {
	Python   string `json:"python"`
	Quart    string `json:"quart"`
	Werkzeug string `json:"werkzeug"`
	Forms    []struct {
		Name        string `json:"name"`
		ContentType string `json:"content_type"`
		BodyB64     string `json:"body_b64"`
		Want        struct {
			Form  [][2]*string `json:"form"`
			Error int          `json:"error"`
		} `json:"want"`
	} `json:"forms"`
	Options []struct {
		Header string          `json:"header"`
		Want   json.RawMessage `json:"want"`
	} `json:"options"`
	Unquote []struct {
		Text     string `json:"text"`
		Encoding string `json:"encoding"`
		Want     string `json:"want"`
	} `json:"unquote"`
}

func loadFormGoldens(t *testing.T) *formGoldens {
	t.Helper()
	raw, err := os.ReadFile(sidecarDir + "/testdata/q1_form_goldens.json")
	if err != nil {
		t.Fatal(err)
	}
	var g formGoldens
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	if len(g.Forms) < 400 || len(g.Options) < 300 || len(g.Unquote) == 0 {
		t.Fatalf("goldens too small: %d forms, %d options, %d unquote", len(g.Forms), len(g.Options), len(g.Unquote))
	}
	return &g
}

// parseMultipart answers every recorded body as Quart does: the form's first
// value per name in order (werkzeug's None name is ""), or 413.
func TestMultipartGoldens(t *testing.T) {
	g := loadFormGoldens(t)
	t.Logf("goldens of CPython %s, Quart %s, werkzeug %s", g.Python, g.Quart, g.Werkzeug)
	nonEmpty := 0
	for _, c := range g.Forms {
		body, err := base64.StdEncoding.DecodeString(c.BodyB64)
		if err != nil {
			t.Fatal(err)
		}
		form, err := parseMultipart(c.ContentType, body)
		if c.Want.Error != 0 {
			if e, ok := err.(*pyExc); !ok || e.Repr != tooLarge().Repr {
				t.Errorf("%s: %v, want %d", c.Name, err, c.Want.Error)
			}
			continue
		}
		if err != nil {
			t.Errorf("%s: %v", c.Name, err)
			continue
		}
		var want [][2]string
		seen := map[string]bool{}
		for _, pair := range c.Want.Form {
			name := ""
			if pair[0] != nil {
				name = *pair[0]
			}
			if !seen[name] {
				seen[name] = true
				want = append(want, [2]string{name, *pair[1]})
			}
		}
		var got [][2]string
		for _, key := range form.Keys() {
			value, _ := form.Get(key)
			got = append(got, [2]string{key, value.(string)})
		}
		if len(want) > 0 {
			nonEmpty++
		}
		if !reflect.DeepEqual(got, want) {
			t.Errorf("%s:\n got %q\nwant %q", c.Name, got, want)
		}
	}
	if nonEmpty < 100 {
		t.Errorf("only %d goldens hold a field", nonEmpty)
	}
}

func TestOptionsHeaderGoldens(t *testing.T) {
	for _, c := range loadFormGoldens(t).Options {
		var want struct {
			value   string
			options map[string]string
		}
		var pair []json.RawMessage
		if err := json.Unmarshal(c.Want, &pair); err != nil || len(pair) != 2 {
			t.Fatalf("%q: %s", c.Header, c.Want)
		}
		_ = json.Unmarshal(pair[0], &want.value)
		_ = json.Unmarshal(pair[1], &want.options)
		value, options := parseOptionsHeader(c.Header)
		if value != want.value || !reflect.DeepEqual(options, want.options) {
			t.Errorf("%q: got %q %q, want %q %q", c.Header, value, options, want.value, want.options)
		}
	}
}

func TestUnquoteGoldens(t *testing.T) {
	for _, c := range loadFormGoldens(t).Unquote {
		if got := pyUnquote(c.Text, c.Encoding); got != c.Want {
			t.Errorf("unquote(%q, %s) = %q, want %q", c.Text, c.Encoding, got, c.Want)
		}
	}
}
