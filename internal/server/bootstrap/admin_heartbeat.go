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

package bootstrap

import (
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/server/local"
	"ragflow/internal/service"
	"ragflow/internal/utility"
)

// StartAdminHeartbeat starts the heartbeat reporter of the API, ingestor,
// syncer or chat-channel server to the admin server, so the admin server lists
// it. The reporter sends this host's first non-loopback IPv4 address. Its first
// report is sent, and answered or failed, before it returns. The reporter then
// runs at the interval, but after a successful report the client sends nothing
// for the next three ticks (AdminClient.SendHeartbeat), so a healthy server
// reports every fourth interval; after a failed report the next tick retries.
// The caller stops the returned task and waits for it.
// It returns nil, and no reporter runs, when the host has no such address or
// the admin client cannot be initialized (no admin server configured).
// local.InitAdminStatus must have run.
func StartAdminHeartbeat(serverType common.ServerType, serverID string, port int, heartBeatInterval time.Duration) *utility.ScheduledTask {
	return startAdminHeartbeat(serverType, serverID, port, heartBeatInterval, utility.GetLocalIP)
}

// startAdminHeartbeat is StartAdminHeartbeat with the host address lookup as
// a parameter.
func startAdminHeartbeat(serverType common.ServerType, serverID string, port int, heartBeatInterval time.Duration,
	localAddress func() (string, error)) *utility.ScheduledTask {
	localIP, err := localAddress()
	if err != nil {
		common.Warn("No local address for the heartbeat service", zap.Error(err))
		return nil
	}

	client := service.NewAdminClient(
		serverType,
		serverID,
		localIP,
		port,
	)
	if err = client.InitHTTPClient(); err != nil {
		common.Warn("Failed to initialize heartbeat service", zap.Error(err))
		return nil
	}

	heartbeatReporter := utility.NewScheduledTask("Heartbeat reporter", heartBeatInterval, func() {
		if err := client.SendHeartbeat(); err == nil {
			local.SetAdminStatus(local.Available, "")
		} else {
			local.SetAdminStatus(local.Unavailable, err.Error())
		}
	})
	heartbeatReporter.Start()
	return heartbeatReporter
}
