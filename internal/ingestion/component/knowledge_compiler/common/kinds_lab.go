package common

// TaskTypeTimeline is the operation-log category of the timeline compile kind.
const TaskTypeTimeline = "Timeline"

// labKindTaskTypes maps the structure template kinds the lab compiles beyond
// the shared switch arms of KindToVariant and KindToTaskType to their
// operation-log category.
var labKindTaskTypes = map[string]string{"timeline": TaskTypeTimeline}
