//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package server

import (
	"errors"
	"fmt"
	"net/url"
	"ragflow/internal/common"
	"ragflow/internal/server/config"
	"regexp"
	"strings"
	"time"
	"unicode"

	"github.com/spf13/viper"
	"go.uber.org/zap"
)

// DefaultConnectTimeout default connection timeout for external services
const DefaultConnectTimeout = 5 * time.Second

var (
	globalConfig *config.Config
	globalViper  *viper.Viper
)

// Init initialize configuration
func Init(configPath string) error {

	v := viper.New()

	// Set configuration file path
	if configPath != "" {
		v.SetConfigFile(configPath)
	} else {
		// Try to load service_conf.yaml from conf directory first
		v.SetConfigName("service_conf")
		v.SetConfigType("yaml")
		v.AddConfigPath("./conf")
		v.AddConfigPath(".")
		v.AddConfigPath("/etc/ragflow/")
	}

	// Read environment variables
	v.SetEnvPrefix("RAGFLOW")
	v.SetEnvKeyReplacer(strings.NewReplacer(".", "_"))
	v.AutomaticEnv()

	// Read configuration file
	if err := v.ReadInConfig(); err != nil {
		var configFileNotFoundError viper.ConfigFileNotFoundError
		if !errors.As(err, &configFileNotFoundError) {
			return fmt.Errorf("read config file error: %w", err)
		}
		common.Info("Config file not found, using environment variables only")
	}

	// Save viper instance
	globalViper = v

	globalConfig = &config.Config{}
	globalConfig.ParseServerNames(v)
	err := globalConfig.ParseGeneralConfig(v)
	if err != nil {
		return fmt.Errorf("parse general config error: %w", err)
	}

	err = globalConfig.ParseDatabaseConfig(v)
	if err != nil {
		return fmt.Errorf("parse database config error: %w", err)
	}

	err = globalConfig.ParseDocEngineConfig(v)
	if err != nil {
		return fmt.Errorf("parse doc engine config error: %w", err)
	}

	err = globalConfig.ParseCacheEngineConfig(v)
	if err != nil {
		return fmt.Errorf("parse cache engine config error: %w", err)
	}

	err = globalConfig.ParseQueueEngineConfig(v)
	if err != nil {
		return fmt.Errorf("parse queue engine config error: %w", err)
	}

	err = globalConfig.ParseAnalyticEngineConfig(v)
	if err != nil {
		return fmt.Errorf("parse analytic engine config error: %w", err)
	}

	err = globalConfig.ParseOpenTelemetryConfig(v)
	if err != nil {
		return fmt.Errorf("parse open telemetry config error: %w", err)
	}

	err = globalConfig.ParseAdminConfig(v)
	if err != nil {
		return fmt.Errorf("parse admin config error: %w", err)
	}

	err = globalConfig.ParseAPIServerConfig(v)
	if err != nil {
		return fmt.Errorf("parse API server config error: %w", err)
	}

	err = globalConfig.ParseIngestorConfig(v)
	if err != nil {
		return fmt.Errorf("parse ingestor config error: %w", err)
	}

	err = globalConfig.ParseSyncerConfig(v)
	if err != nil {
		return fmt.Errorf("parse syncer config error: %w", err)
	}

	err = globalConfig.ParseDeepDocConfig(v)
	if err != nil {
		return fmt.Errorf("parse deepdoc config error: %w", err)
	}

	err = globalConfig.ParseLogConfig(v)
	if err != nil {
		return fmt.Errorf("parse log config error: %w", err)
	}

	err = globalConfig.ParseSMTPConfig(v)
	if err != nil {
		return fmt.Errorf("parse SMTP config error: %w", err)
	}

	err = globalConfig.GetEnvironments()
	if err != nil {
		return fmt.Errorf("get environments error: %w", err)
	}

	err = globalConfig.ParseStorageEngineConfig(v)
	if err != nil {
		return fmt.Errorf("parse storage engine config error: %w", err)
	}

	err = globalConfig.ParseBillingConfig(v)
	if err != nil {
		return fmt.Errorf("parse billing config error: %w", err)
	}

	err = globalConfig.ParseDefaultModelsConfig(v)
	if err != nil {
		return fmt.Errorf("parse default models config error: %w", err)
	}

	err = globalConfig.ParseOAuthConfig(v)
	if err != nil {
		return fmt.Errorf("parse OAuth config error: %w", err)
	}

	err = globalConfig.ParseAuditConfig(v)
	if err != nil {
		return fmt.Errorf("parse audit log config error: %w", err)
	}

	err = globalConfig.ParseIngestLogConfig(v)
	if err != nil {
		return fmt.Errorf("parse ingestion log config error: %w", err)
	}

	return nil
}

// GetConfig gets the global configuration
func GetConfig() *config.Config {
	return globalConfig
}

// SaveConfig returns a function that restores the global configuration Init
// replaces; a test that calls Init passes it to t.Cleanup.
func SaveConfig() (restore func()) {
	cfg, v := globalConfig, globalViper
	return func() { globalConfig, globalViper = cfg, v }
}

// MCPAllowPrivateHosts reports whether self-hosted MCP servers on private
// networks are permitted (ALLOW_ANY_HOST). It is nil-safe:
// an uninitialized global config yields false so callers fail closed instead
// of panicking on a nil *config.Config.
func MCPAllowPrivateHosts() bool {
	if globalConfig == nil {
		return false
	}
	return globalConfig.GetMCPAllowPrivateHosts()
}

// GetAllConfigs collects backend connection settings for administrator inspection.
// ExportConfigs intentionally retains plaintext credentials; the admin configuration
// endpoint restricts access to superusers, while PrintAll masks credentials in logs.
func GetAllConfigs() ([]map[string]interface{}, error) {
	var allConfigs []map[string]interface{}

	// Database
	databaseType := globalConfig.DatabaseType()
	switch databaseType {
	case "mysql", "oceanbase":
		mysqlConfig := globalConfig.GetMySQLConfig()
		exportedMySQLConfigs := mysqlConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedMySQLConfigs)
	case "vastbase":
		vastbaseConfig := globalConfig.GetVastbaseMetaConfig()
		allConfigs = append(allConfigs, vastbaseConfig.ExportConfigs())
	default:
		return nil, fmt.Errorf("not supported database: %s", databaseType)
	}

	// Doc engine
	docEngineType := globalConfig.DocEngineType()
	switch docEngineType {
	case "elasticsearch":
		elasticConfig := globalConfig.GetElasticsearchConfig()
		exportedESConfigs := elasticConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedESConfigs)
	case "infinity":
		infinityConfig := globalConfig.GetInfinityConfig()
		exportedInfinityConfigs := infinityConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedInfinityConfigs)
	case "opensearch":
		openSearchConfig := globalConfig.GetOpenSearchConfig()
		allConfigs = append(allConfigs, openSearchConfig.ExportConfigs())
	case "oceanbase":
		oceanBaseConfig := globalConfig.GetOceanBaseConfig()
		allConfigs = append(allConfigs, oceanBaseConfig.ExportConfigs())
	case "seekdb":
		seekDBConfig := globalConfig.GetSeekDBConfig()
		allConfigs = append(allConfigs, seekDBConfig.ExportConfigs())
	case "qdrant":
		allConfigs = append(allConfigs, globalConfig.GetQdrantConfig().ExportConfigs())
	case "opengauss":
		cfg := globalConfig.GetOpenGaussConfig()
		allConfigs = append(allConfigs, cfg.ExportConfigs())
	case "vastbase":
		vastbaseConfig := globalConfig.GetVastbaseConfig()
		allConfigs = append(allConfigs, vastbaseConfig.ExportConfigs())
	default:
		return nil, fmt.Errorf("not supported doc engine: %s", docEngineType)
	}

	// storage engine
	storageType := globalConfig.StorageEngineType()
	switch storageType {
	case "minio":
		minioConfig := globalConfig.GetMinioConfig()
		exportedMinioConfigs := minioConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedMinioConfigs)
	case "s3":
		s3Config := globalConfig.GetS3Config()
		exportedS3Configs := s3Config.ExportConfigs()
		allConfigs = append(allConfigs, exportedS3Configs)
	case "oss":
		ossConfig := globalConfig.GetOSSConfig()
		exportedOSSConfigs := ossConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedOSSConfigs)
	case "gcs":
		gcsConfig := globalConfig.GetGCSConfig()
		exportedGCSConfigs := gcsConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedGCSConfigs)
	default:
		return nil, fmt.Errorf("not supported storage engine: %s", storageType)
	}

	// cache engine
	cacheType := globalConfig.CacheEngineType()
	switch cacheType {
	// The Go stack talks to Kvrocks. "redis" is accepted for backwards
	// compatibility with the shared service_conf.yaml.template; both map to
	// the same Kvrocks backend, so export the same connection settings.
	case "redis", "kvrocks":
		redisConfig := globalConfig.GetKvrocksConfig()
		exportedRedisConfigs := redisConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedRedisConfigs)
	default:
		return nil, fmt.Errorf("not supported cache engine: %s", cacheType)
	}

	// message queue
	messageQueueType := globalConfig.QueueEngineType()
	switch messageQueueType {
	case "nats":
		natsConfig := globalConfig.GetNATSConfig()
		exportedNatsConfigs := natsConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedNatsConfigs)
	default:
		return nil, fmt.Errorf("not supported message queue: %s", messageQueueType)
	}

	// analytical engine
	olapType := globalConfig.AnalyticEngineType()
	switch olapType {
	case "clickhouse":
		clickhouseConfig := globalConfig.GetClickhouseConfig()
		exportedClickhouseConfigs := clickhouseConfig.ExportConfigs()
		allConfigs = append(allConfigs, exportedClickhouseConfigs)
	default:
		return nil, fmt.Errorf("not supported analytical engine: %s", olapType)
	}

	// tracing engine
	oTelConfig := globalConfig.GetOpenTelemetryConfig()
	exportedOTELConfigs := oTelConfig.ExportConfigs()
	allConfigs = append(allConfigs, exportedOTELConfigs)

	return allConfigs, nil
}

const redactedValue = "<redacted>"

var (
	// secretNouns end a key that names a secret. Keys are matched with their
	// separators removed, because viper lowercases them ("dbPassword" arrives
	// as "dbpassword").
	secretNouns = []string{"password", "passwd", "passphrase", "pwd", "secret", "token", "apikey", "credential", "credentials"}
	// keyQualifiers make a trailing "key" or "keyid" a secret (api_key, http_app_key,
	// access_key_id) while plain keys such as primary_key stay visible.
	keyQualifiers = []string{"api", "access", "private", "app", "secret", "ssh", "account"}
	// schemeStart marks where each URL begins (at the start or after whitespace, ',',
	// '=', ';' or '('; never inside a password); a string is split there so every URL
	// is redacted on its own (host lists, a URL inside a DSN's query).
	schemeStart = regexp.MustCompile(`(?:^|[\s,=;(])([A-Za-z][A-Za-z0-9+.-]*://)`)
	// bareUserinfo finds "user:password@" without a scheme (u:p@tcp(h)/db, //u:p@h);
	// the password runs to the token's last '@', since it may contain '@' itself.
	bareUserinfo = regexp.MustCompile(`(^//|^|[\s=,;(])([^\s:/@]*):[^\s]*@`)
	// queryPattern finds query parameters; secret-named ones (and SAS signatures) are redacted.
	queryPattern  = regexp.MustCompile(`([?&;])([^=&#;\s]+)=([^&#;\s]*)`)
	envAssignment = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_.-]*=`)
)

// isSecretKey reports whether key, lowercased with '_', '-' and '.' removed, names a secret.
func isSecretKey(key string) bool {
	name := strings.NewReplacer("_", "", "-", "", ".", "").Replace(strings.ToLower(key))
	if name == "auth" {
		return true
	}
	for _, noun := range secretNouns {
		if strings.HasSuffix(name, noun) {
			return true
		}
	}
	if strings.HasSuffix(name, "secretid") {
		return true
	}
	for _, suffix := range []string{"keyid", "key"} {
		if base, ok := strings.CutSuffix(name, suffix); ok {
			for _, qualifier := range keyQualifiers {
				if strings.HasSuffix(base, qualifier) {
					return true
				}
			}
			return false
		}
	}
	return false
}

// redactSettings returns a deep copy of settings with every secret value replaced
// by "<redacted>"; the input is left untouched.
func redactSettings(settings map[string]interface{}) map[string]interface{} {
	return redactValue(settings, false).(map[string]interface{})
}

// redactValue redacts value; secret marks everything below a secret-named key.
// Below such a key every scalar except "" is redacted: viper reads a number or a
// boolean as the string it spells.
func redactValue(value interface{}, secret bool) interface{} {
	switch v := value.(type) {
	case map[string]interface{}:
		out := make(map[string]interface{}, len(v))
		for key, item := range v {
			out[key] = redactValue(item, secret || isSecretKey(key))
		}
		return out
	case []interface{}:
		out := make([]interface{}, len(v))
		for i, item := range v {
			out[i] = redactValue(item, secret)
		}
		return out
	case []string:
		out := make([]interface{}, len(v))
		for i, item := range v {
			out[i] = redactValue(item, secret)
		}
		return out
	case string:
		return redactString(v, secret)
	case nil:
		return value
	}
	if secret {
		return redactedValue
	}
	return value
}

func redactString(v string, secret bool) string {
	if v == "" {
		return v
	}
	if secret {
		return redactedValue
	}
	// NAME=VALUE items (environment lists) are classified by NAME.
	if loc := envAssignment.FindStringIndex(v); loc != nil {
		name, val := v[:loc[1]-1], v[loc[1]:]
		if isSecretKey(name) {
			if val == "" {
				return v
			}
			return name + "=" + redactedValue
		}
		return name + "=" + redactCredentials(val)
	}
	return redactCredentials(v)
}

// redactCredentials hides secret-named query values (signatures, tokens, keys) and
// userinfo passwords (or a lone userinfo token) in a non-secret string, leaving the
// rest visible. The query pass runs first, so an '@' inside a query value cannot
// pass for the end of userinfo. A password with unencoded whitespace is not
// recognised: it cannot be told apart from separate words.
func redactCredentials(s string) string {
	s = queryPattern.ReplaceAllStringFunc(s, func(param string) string {
		m := queryPattern.FindStringSubmatch(param)
		if m[3] == "" || !isSecretQueryName(m[2]) {
			return param
		}
		return m[1] + m[2] + "=" + redactedValue
	})
	var out strings.Builder
	var starts [][]int
	for _, m := range schemeStart.FindAllStringSubmatchIndex(s, -1) {
		starts = append(starts, m[2:4])
	}
	out.WriteString(redactBareUserinfo(s[:firstStart(starts, len(s))]))
	for i, loc := range starts {
		end := len(s)
		if i+1 < len(starts) {
			end = starts[i+1][0]
		}
		out.WriteString(redactURLUserinfo(s[loc[0]:end], loc[1]-loc[0]))
	}
	return out.String()
}

func firstStart(starts [][]int, fallback int) int {
	if len(starts) == 0 {
		return fallback
	}
	return starts[0][0]
}

// redactURLUserinfo redacts the userinfo of the URL that part starts with: everything
// between the scheme and the last '@' before the first whitespace. Text after the
// URL gets the bare-userinfo rule.
func redactURLUserinfo(part string, schemeLen int) string {
	token, rest := part, ""
	if i := strings.IndexFunc(part, unicode.IsSpace); i >= 0 {
		token, rest = part[:i], part[i:]
	}
	if at := strings.LastIndex(token, "@"); at > schemeLen {
		userinfo := token[schemeLen:at]
		if user, _, hasPassword := strings.Cut(userinfo, ":"); hasPassword {
			token = token[:schemeLen] + user + ":" + redactedValue + token[at:]
		} else {
			token = token[:schemeLen] + redactedValue + token[at:]
		}
	}
	return token + redactBareUserinfo(rest)
}

func redactBareUserinfo(s string) string {
	return bareUserinfo.ReplaceAllString(s, "${1}${2}:"+redactedValue+"@")
}

// isSecretQueryName classifies a query parameter by its decoded name: secret key
// names, request signatures (sig, X-Amz-Signature) and a bare "key" (API keys).
func isSecretQueryName(name string) bool {
	if decoded, err := url.QueryUnescape(name); err == nil {
		name = decoded
	}
	lower := strings.ToLower(name)
	return lower == "key" || lower == "sig" || strings.HasSuffix(lower, "signature") || isSecretKey(name)
}

// PrintAll prints all configuration settings with secrets redacted
func PrintAll() {
	if globalViper == nil {
		common.Info("Configuration not initialized")
		return
	}

	allSettings := redactSettings(globalViper.AllSettings())
	common.Info("=== All Configurations ===")
	for key, value := range allSettings {
		common.Info("config", zap.String("key", key), zap.Any("value", value))
	}
	common.Info("=== End Configurations ===")
}
