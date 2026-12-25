#!/usr/bin/env ruby
# frozen_string_literal: true

require "yaml"

pkg_path = File.expand_path("../packages/thermal_glide.yaml", __dir__)
doc = YAML.safe_load_file(pkg_path)
raise "YAML root must be a Hash" unless doc.is_a?(Hash)

expected_top = %w[
  shell_command input_select input_datetime input_boolean timer input_number script template sensor automation
]
missing = expected_top - doc.keys
raise "Missing top-level keys: #{missing.join(', ')}" unless missing.empty?

# Verify shell_command daily_glide_summary.csv schema remains strictly 14 columns
init_csv = doc["shell_command"]["init_hvac_summary_csv"]
header_match = init_csv.match(/echo "([^"]+)" >/)
raise "Could not locate daily_glide_summary.csv header" unless header_match
csv_cols = header_match[1].split(",")
raise "Expected 14 CSV columns for NAS compatibility, got #{csv_cols.size}" unless csv_cols.size == 14

# Verify Season Mode input_select
season = doc["input_select"]["hvac_season_mode"]
raise "Missing input_select.hvac_season_mode" unless season
raise "Season mode options mismatch" unless season["options"] == ["Auto", "Cool Only", "Heat Only"]
raise "Season mode must default to Auto" unless season["initial"] == "Auto"

# Verify winter & soft-ramp input_datetime / input_boolean / input_number / script helpers
raise "Missing input_datetime.winter_heat_start" unless doc["input_datetime"].key?("winter_heat_start")

%w[
  thermal_glide_enabled
  b2_guest_mode
  mb_overlap_precool_enabled
  winter_morning_lr_batch
  hvac_manual_soft_ramp_enabled
  hvac_ramp_active_living_room
  hvac_ramp_active_office
  hvac_ramp_active_bedroom_2
  hvac_ramp_active_master_bedroom
  glide_reached_76_early
].each do |k|
  raise "Missing input_boolean.#{k}" unless doc["input_boolean"].key?(k)
end
raise "winter_morning_lr_batch must default to true" unless doc["input_boolean"]["winter_morning_lr_batch"]["initial"] == true
raise "hvac_manual_soft_ramp_enabled must default to true" unless doc["input_boolean"]["hvac_manual_soft_ramp_enabled"]["initial"] == true

%w[
  hvac_override_living_room
  hvac_override_office
  hvac_override_bedroom_2
  hvac_override_master_bedroom
].each do |t|
  raise "Missing timer.#{t}" unless doc["timer"].key?(t)
  raise "timer.#{t} must have restore: true" unless doc["timer"][t]["restore"] == true
end

%w[
  hvac_manual_override_hours
  mb_overlap_floor_temp
  winter_overnight_floor_temp
  winter_evening_ceiling_temp
  winter_morning_outdoor_cutoff
  hvac_soft_ramp_step
  hvac_ramp_target_living_room
  hvac_ramp_target_office
  hvac_ramp_target_bedroom_2
  hvac_ramp_target_master_bedroom
].each do |n|
  raise "Missing input_number.#{n}" unless doc["input_number"].key?(n)
end
raise "winter_overnight_floor_temp must default to 64" unless doc["input_number"]["winter_overnight_floor_temp"]["initial"] == 64
raise "hvac_soft_ramp_step must default to 2.0" unless doc["input_number"]["hvac_soft_ramp_step"]["initial"] == 2.0

raise "Missing script.hvac_apply_soft_ramp_clamp" unless doc["script"].key?("hvac_apply_soft_ramp_clamp")
raise "script.hvac_apply_soft_ramp_clamp must run parallel" unless doc["script"]["hvac_apply_soft_ramp_clamp"]["mode"] == "parallel"

# Verify automation IDs and key architectural invariants
autos = doc["automation"]
ids = autos.map { |a| a["id"] }
raise "Duplicate automation IDs: #{ids}" unless ids.uniq.size == ids.size
raise "Expected 16 automations, got #{ids.size}: #{ids.join(', ')}" unless ids.size == 16

by_id = autos.each_with_object({}) { |a, h| h[a["id"]] = a }
%w[
  hvac_per_zone_manual_override_detector
  hvac_manual_soft_ramp_stepper
  hvac_2am_hard_shutoff_and_archive
  hvac_off_hours_coast_watchdog
  hvac_winter_evening_heating_kickoff
  hvac_winter_heating_step_up_and_coast
  hvac_winter_overnight_floor_guard
  hvac_winter_morning_preheat
].each do |req_id|
  raise "Missing required automation: #{req_id}" unless by_id.key?(req_id)
end

raise "HVAC-6 must use queued mode" unless by_id["hvac_winter_morning_preheat"]["mode"] == "queued"

# Verify HVAC-0 does NOT include itself in ctrl_ids (prevents masking IR Power-ON -> Temp-UP)
hvac0_echo_cond = by_id["hvac_per_zone_manual_override_detector"]["condition"].map { |c| c["value_template"].to_s }.join("\n")
ctrl_ids_match = hvac0_echo_cond.match(/set ctrl_ids = \[(.*?)\]/m)
raise "Could not locate ctrl_ids array in HVAC-0" unless ctrl_ids_match
raise "REGRESSION: HVAC-0 must not include itself in ctrl_ids!" if ctrl_ids_match[1].include?("hvac_per_zone_manual_override_detector")
raise "HVAC-0 must filter hvac_manual_soft_ramp_stepper echoes" unless hvac0_echo_cond.include?("hvac_manual_soft_ramp_stepper")
raise "HVAC-0 must filter script.hvac_apply_soft_ramp_clamp echoes" unless hvac0_echo_cond.include?("script.hvac_apply_soft_ramp_clamp")

# Verify SLZ-KF12NA uses 'low' (not 'quiet') and remains cooling-only in HVAC-3B
fan_triggers = by_id["hvac_cooling_idle_quiet_fan_governor"]["trigger"]
fan_ids = fan_triggers.map { |t| t["id"] }
raise "SLZ-KF12NA should use low|climate.living_room" unless fan_ids.any? { |id| id.start_with?("low|climate.living_room") }
raise "SLZ-KF12NA must not use quiet|climate.living_room" if fan_ids.any? { |id| id.start_with?("quiet|climate.living_room") }
fan_templates = fan_triggers.map { |t| t["value_template"].to_s }.join("\n")
raise "HVAC-3B must remain cooling-only" if fan_templates.include?("'heat'") || fan_templates.include?("'heating'")

# Verify SLZ-KF12NA (climate.living_room) never has climate.set_swing_mode called on it
check_no_lr_swing = lambda do |obj, path|
  case obj
  when Hash
    if obj["action"] == "climate.set_swing_mode"
      eid = obj.dig("target", "entity_id")
      raise "SLZ-KF12NA must not call climate.set_swing_mode at #{path}" if eid.to_s.include?("climate.living_room")
    end
    obj.each { |k, v| check_no_lr_swing.call(v, "#{path}.#{k}") }
  when Array
    obj.each_with_index { |v, i| check_no_lr_swing.call(v, "#{path}[#{i}]") }
  end
end
check_no_lr_swing.call(doc["automation"], "automation")

# Verify mutual-exclusion mode-conflict guards in winter heating kickoff/floor guard and HVAC-6
%w[hvac_winter_evening_heating_kickoff hvac_winter_overnight_floor_guard].each do |wid|
  cond_str = by_id[wid]["condition"].map { |c| c["value_template"].to_s }.join("\n")
  raise "#{wid} must guard against active 'cool' heads" unless cond_str.include?("'cool'")
end
yaml_raw = File.read(pkg_path)
raise "Missing response_variable: export_result in HVAC-5A" unless yaml_raw.include?("response_variable: export_result")
raise "Missing hvac_archive_export_error notification" unless yaml_raw.include?("hvac_archive_export_error")
raise "Missing attributes.id CN105 echo filter in HVAC-0" unless yaml_raw.include?("a.attributes.id")
raise "Missing other_zone_overridden_cool guard in HVAC-6" unless yaml_raw.include?("other_zone_overridden_cool")
raise "Missing hvac_active_soft_ramp_summary template sensor" unless yaml_raw.include?("hvac_active_soft_ramp_summary")

# Verify balanced Jinja2 delimiters across every string value
walk = lambda do |obj, path|
  case obj
  when Hash
    obj.each { |k, v| walk.call(v, "#{path}.#{k}") }
  when Array
    obj.each_with_index { |v, i| walk.call(v, "#{path}[#{i}]") }
  when String
    raise "Unbalanced {{ }} at #{path}" unless obj.scan("{{").size == obj.scan("}}").size
    raise "Unbalanced {% %} at #{path}" unless obj.scan("{%").size == obj.scan("%}").size
  end
end
walk.call(doc, "root")

puts "[PASS] test_yaml.rb: #{ids.size} automations, Season Mode, Winter Glide, Soft-Ramp + clamp script, SLZ-KF12NA invariants, NAS alerting, CSV schema, and Jinja delimiters verified."
