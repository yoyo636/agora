extends SceneTree

var errors: Array = []
var checks: Dictionary = {}


func _initialize() -> void:
	_run.call_deferred()


func _finish() -> void:
	print("ORACLE_RESULT " + JSON.stringify({"ok": errors.is_empty(), "checks": checks, "errors": errors}))
	quit(0 if errors.is_empty() else 1)


func _step(n: int) -> void:
	for i in n:
		await process_frame


func _clock(label: Label) -> int:
	var text: String = label.text.strip_edges()
	if not text.begins_with("Time: "):
		return -1
	return text.substr(6).to_int()


func _wait_clock(label: Label, target: int, max_frames: int) -> void:
	for i in max_frames:
		if _clock(label) >= target:
			return
		await process_frame


func _tap_pause() -> void:
	Input.action_press("pause")
	await _step(2)
	Input.action_release("pause")
	await _step(2)


func _run() -> void:
	for action in ["move_left", "move_right", "pause"]:
		if not InputMap.has_action(action):
			errors.append("missing input action: " + action)
		elif InputMap.action_get_events(action).is_empty():
			errors.append("input action %s has no bound key" % action)

	var packed: PackedScene = load("res://main.tscn") as PackedScene
	if packed == null:
		errors.append("res://main.tscn failed to load")
		_finish()
		return
	var scene: Node = packed.instantiate()
	get_root().add_child(scene)

	var time_label: Label = scene.find_child("TimeLabel", true, false) as Label
	if time_label == null:
		errors.append("main scene has no Label named TimeLabel")
		_finish()
		return
	var pause_label: Label = scene.find_child("PauseLabel", true, false) as Label
	if pause_label == null:
		errors.append("main scene has no Label named PauseLabel")
		_finish()
		return
	var ui: CanvasLayer = scene.find_child("UI", true, false) as CanvasLayer
	if ui == null:
		errors.append("main scene has no CanvasLayer named UI")
		_finish()
		return
	checks["ui_process_mode"] = ui.process_mode
	if ui.process_mode != Node.PROCESS_MODE_ALWAYS:
		errors.append("UI must run with process_mode ALWAYS so it reacts while paused")

	checks["initial_time_text"] = time_label.text
	if _clock(time_label) != 0:
		errors.append("TimeLabel must start at 'Time: 0', got '%s'" % time_label.text)
	checks["initial_pause_text"] = pause_label.text
	if pause_label.text != "Running":
		errors.append("PauseLabel must start at 'Running', got '%s'" % pause_label.text)

	# Wait until the gameplay clock ticks at least once (frames are uncapped headless).
	await _wait_clock(time_label, 1, 6000)
	var before_pause: int = _clock(time_label)
	checks["clock_before_pause"] = before_pause
	if before_pause < 1:
		errors.append("TimeLabel must advance while running, got %d" % before_pause)

	# First pause
	await _tap_pause()
	checks["paused_after_first_tap"] = paused
	checks["pause_text_after_first_tap"] = pause_label.text
	if not paused:
		errors.append("pressing pause must set get_tree().paused = true")
	if pause_label.text != "Paused":
		errors.append("PauseLabel must read 'Paused' while paused, got '%s'" % pause_label.text)
	var frozen_at: int = _clock(time_label)
	await _step(600)
	checks["clock_while_paused"] = _clock(time_label)
	checks["paused_after_waiting"] = paused
	if _clock(time_label) != frozen_at:
		errors.append("TimeLabel must not advance while paused: %d -> %d" % [frozen_at, _clock(time_label)])
	if not paused:
		errors.append("the tree must stay paused until the pause action is pressed again")

	# Second tap resumes
	await _tap_pause()
	checks["paused_after_second_tap"] = paused
	checks["pause_text_after_second_tap"] = pause_label.text
	if paused:
		errors.append("pressing pause again must set get_tree().paused = false")
	if pause_label.text != "Running":
		errors.append("PauseLabel must read 'Running' after resuming, got '%s'" % pause_label.text)
	await _wait_clock(time_label, frozen_at + 1, 6000)
	var after_resume: int = _clock(time_label)
	checks["clock_after_resume"] = after_resume
	if after_resume <= frozen_at:
		errors.append("TimeLabel must keep advancing after resuming: %d -> %d" % [frozen_at, after_resume])

	# Player must be pausable (not ALWAYS)
	var player: Node = scene.find_child("Player", true, false)
	if player == null:
		errors.append("main scene has no Player node")
	else:
		checks["player_process_mode"] = player.process_mode
		if player.process_mode == Node.PROCESS_MODE_ALWAYS:
			errors.append("Player must stay pausable, not PROCESS_MODE_ALWAYS")

	_finish()
