extends SceneTree

const SAVE_PATH := "user://save.json"

var errors: Array = []
var checks: Dictionary = {}


func _initialize() -> void:
	_run.call_deferred()


func _finish() -> void:
	print("ORACLE_RESULT " + JSON.stringify({"ok": errors.is_empty(), "checks": checks, "errors": errors}))
	quit(0 if errors.is_empty() else 1)


func _remove_save() -> void:
	if FileAccess.file_exists(SAVE_PATH):
		DirAccess.remove_absolute(ProjectSettings.globalize_path(SAVE_PATH))


func _run() -> void:
	for action in ["move_left", "move_right", "jump"]:
		if not InputMap.has_action(action):
			errors.append("missing input action: " + action)
		elif InputMap.action_get_events(action).is_empty():
			errors.append("input action %s has no bound key" % action)

	var packed: PackedScene = load("res://main.tscn") as PackedScene
	if packed == null:
		errors.append("res://main.tscn failed to load")
		_finish()
		return
	var game: Node = packed.instantiate()
	get_root().add_child(game)
	if not game.has_method("save_game") or not game.has_method("load_game"):
		errors.append("Game root must implement save_game() and load_game()")
		_finish()
		return
	var player: CharacterBody3D = game.find_child("Player", true, false) as CharacterBody3D
	if player == null:
		errors.append("main scene has no CharacterBody3D named Player")
		_finish()
		return
	var label: Label = game.find_child("ScoreLabel", true, false) as Label
	if label == null:
		errors.append("main scene has no Label named ScoreLabel")
		_finish()
		return
	player.set_physics_process(false)

	_remove_save()
	checks["load_missing"] = game.load_game()
	if checks["load_missing"] != false:
		errors.append("load_game must return false when no save file exists")

	# write a save from a known state
	player.global_position = Vector3(4.0, 1.0, -2.0)
	player.velocity = Vector3(1.0, 0.0, 0.0)
	game.score = 7
	game.save_game()
	checks["save_exists"] = FileAccess.file_exists(SAVE_PATH)
	if not checks["save_exists"]:
		errors.append("save_game did not write user://save.json")
	else:
		var raw: String = FileAccess.get_file_as_string(SAVE_PATH)
		var parsed = JSON.parse_string(raw)
		var ok_shape: bool = typeof(parsed) == TYPE_DICTIONARY
		if ok_shape:
			ok_shape = int(parsed.get("version", 0)) == 1 and int(parsed.get("score", -1)) == 7
			var p = parsed.get("player", null)
			ok_shape = ok_shape and typeof(p) == TYPE_DICTIONARY and p.has("x") and p.has("y") and p.has("z")
		checks["saved_json_ok"] = ok_shape
		if not ok_shape:
			errors.append("save file must be JSON with version 1, score 7 and player x/y/z; got: " + raw.substr(0, 160))

	# move away, reset, then load back
	player.global_position = Vector3(0.0, 1.0, 0.0)
	game.score = 0
	var loaded = game.load_game()
	checks["load_ok"] = loaded
	if loaded != true:
		errors.append("load_game should return true for a valid save")
	var dist: float = player.global_position.distance_to(Vector3(4.0, 1.0, -2.0))
	checks["restored_distance"] = dist
	if dist > 0.01:
		errors.append("load_game did not restore the player position (off by %.4f m)" % dist)
	checks["restored_velocity_x"] = player.velocity.x
	if abs(player.velocity.x) > 0.001:
		errors.append("load_game must zero the player velocity, got x=%.3f" % player.velocity.x)
	checks["restored_score"] = int(game.score)
	if int(game.score) != 7:
		errors.append("load_game did not restore score 7, got %s" % str(game.score))
	checks["restored_label"] = label.text
	if label.text != "Score: 7":
		errors.append("load_game must update ScoreLabel to 'Score: 7', got '%s'" % label.text)

	# corrupt file: must return false and leave state untouched
	var w := FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	w.store_string("{not valid json")
	w.close()
	var before_pos: Vector3 = player.global_position
	var before_score: int = int(game.score)
	var bad = game.load_game()
	checks["load_corrupt"] = bad
	if bad != false:
		errors.append("load_game must return false for malformed JSON")
	if int(game.score) != before_score or player.global_position.distance_to(before_pos) > 0.01:
		errors.append("a failed load_game must not change score or player position")
	checks["label_after_corrupt"] = label.text
	if label.text != "Score: 7":
		errors.append("a failed load_game must not change ScoreLabel, got '%s'" % label.text)

	# valid JSON but missing required fields: also rejected
	w = FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	w.store_string("{\"version\": 1}")
	w.close()
	var incomplete = game.load_game()
	checks["load_incomplete"] = incomplete
	if incomplete != false:
		errors.append("load_game must return false when required fields are missing")

	_remove_save()
	_finish()
