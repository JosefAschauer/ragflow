# Builds one overlay file per mutant; each replacement must match exactly once.
import os, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../../.."))
SRC = ROOT + "/internal/dao/model_type_layout_migration.go"
DBSRC = ROOT + "/internal/dao/database.go"
OUT = sys.argv[1] if len(sys.argv) > 1 else sys.exit("usage: make_mutants.py <overlay dir>")
s = open(SRC).read()
d = open(DBSRC).read()

STEP = "\tif err = migrateModelTypeLayout(ctx, db); err != nil {\n\t\treturn err\n\t}\n"
LAB = "\tif state.LabMarker {\n\t\t// Lab lineage"
F_IF = "\tif !state.LabMarker && !state.DecisionSchema {\n"
E2_IF = "if referenced := rowsWhere(r128, func(row modelTypeLayoutRow) bool { return state.VisionRefs[row.ID] }); len(referenced) > 0 {"
E2_RET = "\t\t\treturn refuse(\"E\", layoutVisionReferenceOnDecision, \"a dataset's parser_config names a bit-128 row as its \"+\n\t\t\t\t\"tenant_vision_retrieval_id\", referenced)"
TX = "\treturn db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {\n"
ENSURE = "\tif err := ensureMigrationVersionTable(ctx, db); err != nil {\n\t\treturn fmt.Errorf(\"%s step: ensure system_settings: %w\", modelTypeLayoutMarker, err)\n\t}\n"

REFPROBE = "has, err := catalog.hasColumn(table, \"tenant_decision_id\")"
M = {
 "M01": [("\tif state.MarkerPresent {\n\t\tif state.Marker", "\tif state.MarkerPresent && state.Marker != modelTypeLayoutValue {\n\t\tif state.Marker")],
 "M02": [("if state.Marker == modelTypeLayoutValue {", "if true {")],
 "M03": [("\thasTenantModel, err := catalog.hasTable(\"tenant_model\")\n\tif err != nil {\n\t\treturn state, err\n\t}\n", "\thasTenantModel, err := catalog.hasTable(\"tenant_model\")\n\tif err != nil {\n\t\treturn state, err\n\t}\n\tif !hasTenantModel {\n\t\treturn state, fmt.Errorf(\"no tenant_model\")\n\t}\n")],
 "M04": [("func(row modelTypeLayoutRow) bool { return row.ModelType&upstreamDecisionBit != 0 })", "func(row modelTypeLayoutRow) bool { return row.ModelType >= upstreamDecisionBit })")],
 "M05": [("var id, provider, instance, name, modelType sql.NullString", "var id, provider, instance, name sql.NullString\n\t\t\tvar modelType sql.NullInt64"),
         ("ModelType: mergeTenantModelTypeBits(modelType.String)})", "ModelType: int(modelType.Int64)})"),
         ("state.TextColumn = !strings.Contains(strings.ToLower(modelType), \"int\")", "state.TextColumn = false && modelType != \"\"")],
 "M05b": [("\tif state.TextColumn && len(r128) > 0 {\n", "\tif state.TextColumn {\n\t\tr128 = nil\n\t}\n\tif false {\n")],
 "M06": [(LAB, "\tif false {\n\t\t// Lab lineage")],
 "M07": [("\t\tif len(referenced) > 0 {\n\t\t\treturn refuse(\"D\"", "\t\tif false && len(referenced) > 0 {\n\t\t\treturn refuse(\"D\"")],
 "M08": [('[]string{"user_tenant", "dialog", "tenant"}', '[]string{"user_tenant"}')],
 "M09": [("return row.ModelType&labDecisionBit == 0 && state.DecisionRefs[row.ID]", "return state.DecisionRefs[row.ID]")],
 "M10a": [("next := (row.ModelType &^ upstreamDecisionBit) | labDecisionBit", "next := row.ModelType | labDecisionBit")],
 "M10b": [("next := (row.ModelType &^ upstreamDecisionBit) | labDecisionBit", "next := labDecisionBit")],
 "M11": [("\t\t}); len(lab) > 0 {", "\t\t}); false && len(lab) > 0 {")],
 "M11b": [("return row.ModelType&(labVisionRerankBit|labDecisionBit) != 0", "return row.ModelType&labVisionRerankBit != 0")],
 "M12a": [(F_IF, F_IF + "\t\treturn modelTypeLayoutPlan{Cell: \"F\", Action: layoutRenumber, Rows: r128}\n\t}\n\tif false {\n")],
 "M12b": [(F_IF, F_IF + "\t\treturn modelTypeLayoutPlan{Cell: \"F\", Action: layoutMark}\n\t}\n\tif false {\n")],
 "M14": [(TX, "\tif err := db.WithContext(ctx).Create(&entity.SystemSettings{Name: modelTypeLayoutMarker, Source: \"migration\", DataType: \"string\", Value: modelTypeLayoutValue}).Error; err != nil {\n\t\treturn err\n\t}\n" + TX)],
 "M15": [("\t\t\tcase modelTypeLayoutMarker:\n\t\t\t\tstate.MarkerPresent, state.Marker = true, setting.Value\n", "\t\t\tcase modelTypeLayoutMarker:\n")],
 "M16": [("\t\t\t\tstate.LabMarker = true\n", "\t\t\t\tstate.LabMarker = setting.Value == forkSettingsBackfillVersion\n")],
 "M18": [(REFPROBE, "has, err := catalog.hasTable(table)")],
 "M19": [(REFPROBE, REFPROBE + "\n\t\tif table == \"user_tenant\" {\n\t\t\thas, _ = catalog.hasTable(table)\n\t\t}")],
 "M27": [("if state.DecisionSchema, err = catalog.hasColumn(\"dialog\", \"decision_id\"); err != nil {", "if state.DecisionSchema = scoped.Migrator().HasTable(\"dialog\") && scoped.Migrator().HasColumn(\"dialog\", \"decision_id\"); err != nil {")],
 "M28": [("\"SELECT type FROM pragma_table_info(?) WHERE name = ?\"", "\"SELECT type FROM pragma_table_info(?) WHERE name LIKE '%' || ?\"")],
 "M29": [("\tif err != nil {\n\t\treturn false, fmt.Errorf(\"probe table %s: %w\", table, err)\n\t}\n", "\tif err != nil {\n\t\treturn false, nil\n\t}\n"),
         ("\tif err != nil {\n\t\treturn \"\", false, fmt.Errorf(\"probe column %s.%s: %w\", table, column, err)\n\t}\n\tdefer rows.Close()", "\tif err != nil {\n\t\treturn \"\", false, nil\n\t}\n\tdefer rows.Close()")],
 "M30": [("\tif err := layoutScanOne(db, &schema, query); err != nil {\n\t\treturn catalog, fmt.Errorf(\"read the current schema: %w\", err)\n\t}\n\tif !schema.Valid || schema.String == \"\" {\n\t\treturn catalog, errors.New(\"read the current schema: none selected\")\n\t}\n", "\t_ = layoutScanOne(db, &schema, query)\n")],
 "M31": [("\tif state.MarkerPresent {\n\t\treturn state, nil\n\t}\n", "")],
 "M32": [("\tif _, err := decoder.Token(); err != io.EOF {\n\t\treturn \"\", false\n\t}\n", "\t_ = io.EOF\n")],
 "M20": [('[]string{"user_tenant", "dialog", "tenant"}', '[]string{"user_tenant", "dialog"}')],
 "M21": [(ENSURE, ""), (TX, TX + "\t\tif err := ensureMigrationVersionTable(ctx, tx); err != nil {\n\t\t\treturn err\n\t\t}\n")],
 "M22a": [("\t\tif state.ForkTables {\n", "\t\tif false {\n")],
 "M22b": [("\tif state.ForkTables, err = catalog.hasTable(\"fork_dataset_profile\"); err != nil {\n", "\tif state.ForkTables, err = catalog.hasTable(\"fork_dataset_profile\"); err == nil && state.ForkTables {\n\t\tvar n int64\n\t\tscoped.Table(\"fork_dataset_profile\").Count(&n)\n\t\tstate.ForkTables = n > 0\n\t}\n\tif err != nil {\n")],
 "M23a": [(E2_IF, E2_IF.replace("len(referenced) > 0 {", "false && len(referenced) > 0 {"))],
 "M23b": [(E2_RET, "\t\t\treturn modelTypeLayoutPlan{Cell: \"E\", Action: layoutRenumber, Rows: rowsWhere(r128, func(row modelTypeLayoutRow) bool { return !state.VisionRefs[row.ID] })}")],
 "M23c": [("\tcase json.Number:\n\t\treturn value.String(), true\n", "\tcase json.Number:\n\t\treturn \"\", false\n")],
 "M24a": [(E2_IF, E2_IF.replace("len(referenced) > 0 {", "len(state.VisionRefs) > 0 {"))],
 "M24b": [("\t\t\tif id, ok := parserConfigVisionRetrievalID(config.String); ok {\n", "\t\t\tif strings.Contains(config.String, \"tenant_vision_retrieval_id\") && !json.Valid([]byte(config.String)) {\n\t\t\t\treturn state, fmt.Errorf(\"malformed parser_config\")\n\t\t\t}\n\t\t\tif id, ok := parserConfigVisionRetrievalID(config.String); ok {\n")],
 "M25": [("\t\tif state.ForkTenantColumn {\n", "\t\tif false {\n")],
 "M26": [(LAB, "\tif state.ForkTables {\n\t\treturn refuse(\"D\", layoutLabTablesInUpstream, \"e1 outside cell E\", r128)\n\t}\n" + LAB)],
}
BACKFILL = "\tif err = migrateForkSettingsBackfill(ctx, db); err != nil {\n\t\treturn fmt.Errorf(\"failed to backfill fork settings: %w\", err)\n\t}\n"
AUTOM = "\tif err = migrateBillingSchemaEE(ctx, db); err != nil {\n"
LOCK = "\tif migrateDB {\n"
DM = {
 "M13a": [(STEP, ""), (BACKFILL, BACKFILL + STEP)],
 "M13b": [(STEP, ""), (AUTOM, STEP + AUTOM)],
 "M17": [(STEP, ""), (LOCK, LOCK + "\t\tif err = migrateModelTypeLayout(ctx, DB); err != nil {\n\t\t\treturn err\n\t\t}\n")],
}
def build(name, text, reps, fname):
    for old, new in reps:
        n = text.count(old)
        if n != 1:
            sys.exit(f"{name}: anchor found {n} times: {old[:70]!r}")
        text = text.replace(old, new)
    os.makedirs(f"{OUT}/{name}", exist_ok=True)
    open(f"{OUT}/{name}/{fname}", "w").write(text)
for k, v in M.items(): build(k, s, v, "model_type_layout_migration.go")
for k, v in DM.items(): build(k, d, v, "database.go")
print("built", len(M) + len(DM))
