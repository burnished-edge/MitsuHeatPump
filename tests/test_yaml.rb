#!/usr/bin/env ruby
# frozen_string_literal: true

require "yaml"

pkg_path = File.expand_path("../packages/thermal_glide.yaml", __dir__)
doc = YAML.safe_load_file(pkg_path)
raise "YAML root must be a Hash" unless doc.is_a?(Hash)

expected_top = %w[shell_command input_datetime input_boolean timer input_number template sensor automation]
missing = expected_top - doc.keys
raise "Missing top-level keys: #{missing.join(', ')}" unless missing.empty?

# Verify key control helpers exist
%w[thermal_glide_enabled b2_guest_mode mb_overlap_precool_enabled glide_reached_76_early].each do |k|
  raise "Missing input_boolean.#{k}" unless doc["input_boolean"].key?(k)
end

%w[
  hvac_override_living_room
  hvac_override_office
  hvac_override_bedroom_2
  hvac_override_master_bedroom
].each do |t|
  raise "Missing timer.#{t}" unless doc["timer"].key?(t)
  raise "timer.#{t} must have restore: true" unless doc["timer"][t]["restore"] == true
end

raise "Missing input_number.hvac_manual_override_hours" unless doc["input_number"].key?("hvac_manual_override_hours")
raise "Missing input_number.mb_overlap_floor_temp" unless doc["input_number"].key?("mb_overlap_floor_temp")

# Verify automation IDs and key architectural invariants
autos = doc["automation"]
ids = autos.map { |a| a["id"] }
raise "Duplicate automation IDs: #{ids}" unless ids.uniq.size == ids.size
raise "Expected 12 automations, got #{ids.size}" unless ids.size == 12

by_id = autos.each_with_object({}) { |a, h| h[a["id"]] = a }
raise "Missing HVAC-0 auto override detector" unless by_id["hvac_per_zone_manual_override_detector"]
raise "HVAC-5A and HVAC-5B must be separated" unless by_id["hvac_2am_hard_shutoff_and_archive"] && by_id["hvac_off_hours_coast_watchdog"]
raise "HVAC-6 must use queued mode" unless by_id["hvac_winter_morning_preheat"]["mode"] == "queued"

# Verify SLZ-KF12NA uses 'low' (not 'quiet') in HVAC-3B fan governor
fan_triggers = by_id["hvac_cooling_idle_quiet_fan_governor"]["trigger"].map { |t| t["id"] }
raise "SLZ-KF12NA should use low|climate.living_room" unless fan_triggers.any? { |id| id.start_with?("low|climate.living_room") }
raise "SLZ-KF12NA must not use quiet|climate.living_room" if fan_triggers.any? { |id| id.start_with?("quiet|climate.living_room") }

# Verify response_variable failure alerting & attributes.id CN105 echo filtering
yaml_raw = File.read(pkg_path)
raise "Missing response_variable: export_result in HVAC-5A" unless yaml_raw.include?("response_variable: export_result")
raise "Missing hvac_archive_export_error notification" unless yaml_raw.include?("hvac_archive_export_error")
raise "Missing attributes.id CN105 echo filter in HVAC-0" unless yaml_raw.include?("a.attributes.id")
raise "Missing other_zone_overridden_cool guard in HVAC-6" unless yaml_raw.include?("other_zone_overridden_cool")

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

puts "[PASS] test_yaml.rb: #{ids.size} automations, 4 per-zone override timers, CN105 echo filter, SLZ-KF12NA low-fan rule, NAS alerting, and Jinja delimiters verified."
