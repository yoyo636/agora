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
		await physics_frame


func _expect_label(label: Label, want: String, context: String) -> void:
	checks["label_" + context] = label.text
	if label.text != want:
		errors.append("ScoreLabel after %s must be '%s', got '%s'" % [context, want, label.text])


func _run() -> void:
	for action in ["move_left", "move_right", "restart"]:
		if not InputMap.has_action(action):
			errors.append("missing input action: " + action)
		elif InputMap.action_get_events(action).is_empty():
			errors.append("input action %s has no bound key" % action)

	var packed: PackedScene = load("res://main.tscn") as PackedScene
	if packed == null:
		errors.append("res://main.tscn failed to load")
		_finish()
		return
	var level: Node = packed.instantiate()
	get_root().add_child(level)

	for method in ["add_score", "hit_hazard", "restart"]:
		if not level.has_method(method):
			errors.append("Level root is missing method %s" % method)
			_finish()
			return

	var player: CharacterBody3D = level.find_child("Player", true, false) as CharacterBody3D
	if player == null:
		errors.append("main scene has no CharacterBody3D named Player")
		_finish()
		return
	var label: Label = level.find_child("ScoreLabel", true, false) as Label
	if label == null:
		errors.append("main scene has no Label named ScoreLabel")
		_finish()
		return
	if level.find_child("Floor", true, false) == null:
		errors.append("main scene has no StaticBody3D named Floor")

	var areas := {}
	for area_name in ["Coin_1", "Coin_2", "Coin_3", "Hazard_1", "Hazard_2", "Hazard_3"]:
		var area: Area3D = level.find_child(area_name, true, false) as Area3D
		if area == null:
			errors.append("main scene has no Area3D named %s" % area_name)
			continue
		var sphere: CollisionShape3D = null
		for child in area.get_children():
			if child is CollisionShape3D:
				sphere = child
				break
		if sphere == null or not (sphere.shape is SphereShape3D):
			errors.append("%s needs a CollisionShape3D with a SphereShape3D" % area_name)
		elif absf((sphere.shape as SphereShape3D).radius - 0.6) > 0.02:
			errors.append("%s collider must have radius 0.6, got %.2f" % [area_name, (sphere.shape as SphereShape3D).radius])
		areas[area_name] = area
	if areas.size() != 6:
		_finish()
		return

	_expect_label(label, "Score: 0 | Lives: 3", "scene start")

	# Collect two coins by teleporting the player onto them
	player.set_physics_process(false)
	for entry in [["Coin_1", "Score: 1 | Lives: 3"], ["Coin_2", "Score: 2 | Lives: 3"]]:
		var area: Area3D = areas[entry[0]]
		player.global_position = area.global_position
		await _step(3)
		await process_frame
		_expect_label(label, entry[1], "collecting " + entry[0])
		checks[entry[0] + "_freed"] = level.find_child(entry[0], true, false) == null
		if level.find_child(entry[0], true, false) != null:
			errors.append("%s must free itself after scoring" % entry[0])

	# Revisiting the first coin spot must not score again
	player.global_position = Vector3(-3.0, 1.0, 0.0)
	await _step(4)
	_expect_label(label, "Score: 2 | Lives: 3", "revisiting Coin_1 spot")

	# Three hazards drain three lives, then the game is over
	var hazard_order := [["Hazard_1", "Score: 2 | Lives: 2"], ["Hazard_2", "Score: 2 | Lives: 1"], ["Hazard_3", "GAME OVER (Score: 2)"]]
	for entry in hazard_order:
		var hazard: Area3D = areas[entry[0]]
		player.global_position = hazard.global_position
		await _step(4)
		await process_frame
		_expect_label(label, entry[1], "hitting " + entry[0])
		checks[entry[0] + "_freed"] = level.find_child(entry[0], true, false) == null
	checks["player_after_hazard_x"] = absf(player.global_position.x)
	if absf(player.global_position.x) > 0.1 or absf(player.global_position.z) > 0.1:
		errors.append("after a hazard the Player must be back near (0, 1, 0), got %s" % str(player.global_position))

	# After game over everything is ignored
	player.global_position = (areas["Coin_3"] as Area3D).global_position
	await _step(4)
	_expect_label(label, "GAME OVER (Score: 2)", "coin after game over")
	if level.find_child("Coin_3", true, false) == null:
		errors.append("Coin_3 must survive untouched after game over")
	level.call("add_score", 5)
	_expect_label(label, "GAME OVER (Score: 2)", "add_score after game over")
	level.call("hit_hazard")
	_expect_label(label, "GAME OVER (Score: 2)", "hit_hazard after game over")

	# Restart resets the loop and Coin_3 becomes collectable again
	level.call("restart")
	await _step(3)
	_expect_label(label, "Score: 0 | Lives: 3", "after restart")
	if absf(player.global_position.x) > 0.1:
		errors.append("restart must teleport the Player back to (0, 1, 0), got %s" % str(player.global_position))
	player.global_position = (areas["Coin_3"] as Area3D).global_position
	await _step(4)
	await process_frame
	_expect_label(label, "Score: 1 | Lives: 3", "collecting Coin_3 after restart")
	checks["coin3_freed_after_restart"] = level.find_child("Coin_3", true, false) == null

	_finish()
