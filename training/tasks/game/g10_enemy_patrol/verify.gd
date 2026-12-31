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
	var level: Node = packed.instantiate()
	get_root().add_child(level)

	var player: CharacterBody3D = level.find_child("Player", true, false) as CharacterBody3D
	if player == null:
		errors.append("main scene has no CharacterBody3D named Player")
		_finish()
		return
	var enemy: CharacterBody3D = level.find_child("Enemy", true, false) as CharacterBody3D
	if enemy == null:
		errors.append("main scene has no CharacterBody3D named Enemy")
		_finish()
		return
	var label: Label = level.find_child("StateLabel", true, false) as Label
	if label == null:
		errors.append("main scene has no Label named StateLabel")
		_finish()
		return
	var ui: CanvasLayer = level.find_child("UI", true, false) as CanvasLayer
	if ui == null:
		errors.append("main scene has no CanvasLayer named UI")
		_finish()
		return
	var floor_body: StaticBody3D = level.find_child("Floor", true, false) as StaticBody3D
	if floor_body == null:
		errors.append("main scene has no StaticBody3D named Floor")
		_finish()
		return
	checks["player_script"] = player.get_script() != null
	checks["enemy_script"] = enemy.get_script() != null
	if player.get_script() == null:
		errors.append("Player has no script attached")
	if enemy.get_script() == null:
		errors.append("Enemy has no script attached")

	for node_name in ["Player", "Enemy"]:
		var body: CharacterBody3D = level.find_child(node_name, true, false) as CharacterBody3D
		var shape_node: CollisionShape3D = null
		for child in body.get_children():
			if child is CollisionShape3D:
				shape_node = child
				break
		if shape_node == null or not (shape_node.shape is CapsuleShape3D):
			errors.append("%s needs a CollisionShape3D with a CapsuleShape3D" % node_name)
		else:
			var capsule: CapsuleShape3D = shape_node.shape as CapsuleShape3D
			checks[node_name + "_capsule"] = [snappedf(capsule.radius, 0.01), snappedf(capsule.height, 0.01)]
			var want_radius: float = 0.4 if node_name == "Player" else 0.5
			if absf(capsule.radius - want_radius) > 0.02 or absf(capsule.height - 1.8) > 0.02:
				errors.append("%s capsule must be radius %.1f height 1.8, got %.2f/%.2f" % [node_name, want_radius, capsule.radius, capsule.height])

	checks["player_start"] = [snappedf(player.global_position.x, 0.01), snappedf(player.global_position.y, 0.01), snappedf(player.global_position.z, 0.01)]
	checks["enemy_start"] = [snappedf(enemy.global_position.x, 0.01), snappedf(enemy.global_position.y, 0.01), snappedf(enemy.global_position.z, 0.01)]
	if absf(player.global_position.x) > 0.05 or absf(player.global_position.y - 1.0) > 0.05 or absf(player.global_position.z) > 0.05:
		errors.append("Player must start at (0, 1, 0), got %s" % [player.global_position])
	if absf(enemy.global_position.x + 4.0) > 0.05 or absf(enemy.global_position.y - 1.0) > 0.05 or absf(enemy.global_position.z) > 0.05:
		errors.append("Enemy must start at (-4, 1, 0), got %s" % [enemy.global_position])

	# keep the player still and far away while measuring the patrol
	player.set_physics_process(false)
	player.global_position = Vector3(0.0, 1.0, 20.0)
	if not ("state" in enemy):
		errors.append("Enemy must expose a public `state` String")
		_finish()
		return
	checks["state_initial"] = str(enemy.get("state"))
	checks["label_initial"] = label.text
	if str(enemy.get("state")) != "Patrol":
		errors.append("Enemy state must start as Patrol, got '%s'" % str(enemy.get("state")))
	if label.text != "Patrol":
		errors.append("StateLabel must start as 'Patrol', got '%s'" % label.text)

	# --- patrol speed: 2.0 m/s along +X for 60 physics frames ---
	var x_start: float = enemy.global_position.x
	await _step(60)
	var patrol_dx: float = enemy.global_position.x - x_start
	checks["patrol_dx_1s"] = snappedf(patrol_dx, 0.001)
	checks["patrol_state"] = str(enemy.get("state"))
	checks["patrol_label"] = label.text
	if patrol_dx < 1.65 or patrol_dx > 2.35:
		errors.append("Enemy must patrol at 2.0 m/s toward +X (expected 2.0 m in 1.0 s), moved %.3f m" % patrol_dx)
	if absf(enemy.global_position.y - 1.0) > 0.05 or absf(enemy.global_position.z) > 0.05:
		errors.append("Enemy patrol must stay on the X axis at Y = 1, got %s" % [enemy.global_position])
	if str(enemy.get("state")) != "Patrol" or label.text != "Patrol":
		errors.append("Enemy must stay in Patrol while the player is out of range, got state '%s' label '%s'" % [str(enemy.get("state")), label.text])

	# --- detection: player placed 2.5 m ahead on X ---
	player.global_position = Vector3(enemy.global_position.x + 2.5, 1.0, 0.0)
	await _step(2)
	checks["chase_state"] = str(enemy.get("state"))
	checks["chase_label"] = label.text
	if str(enemy.get("state")) != "Chase" or label.text != "Chase":
		errors.append("Enemy must switch to Chase when the player is within 3.0 m, got state '%s' label '%s'" % [str(enemy.get("state")), label.text])
		_finish()
		return

	# --- chase speed: 3.5 m/s for 30 physics frames (0.5 s) ---
	var x_chase_start: float = enemy.global_position.x
	await _step(30)
	var chase_dx: float = enemy.global_position.x - x_chase_start
	checks["chase_dx_half_second"] = snappedf(chase_dx, 0.001)
	if chase_dx < 1.25 or chase_dx > 2.1:
		errors.append("Enemy must chase at 3.5 m/s toward the player (expected about 1.75 m in 0.5 s), moved %.3f m" % chase_dx)

	# --- stop distance: closes the rest of the 2.5 m gap and stops at 0.5 m ---
	await _step(90)
	var gap: float = absf(player.global_position.x - enemy.global_position.x)
	checks["stop_gap"] = snappedf(gap, 0.001)
	checks["chase_state_after_stop"] = str(enemy.get("state"))
	if gap < 0.35 or gap > 0.7:
		errors.append("Enemy must stop within 0.5 m of the player without overshooting, gap %.3f m" % gap)
	if str(enemy.get("state")) != "Chase" or label.text != "Chase":
		errors.append("Enemy must stay in Chase while the player is in range, got state '%s' label '%s'" % [str(enemy.get("state")), label.text])

	# --- back to patrol when the player leaves the 3.0 m range ---
	await _step(10)
	player.global_position = Vector3(enemy.global_position.x + 8.0, 1.0, 0.0)
	await _step(2)
	checks["return_state"] = str(enemy.get("state"))
	checks["return_label"] = label.text
	if str(enemy.get("state")) != "Patrol" or label.text != "Patrol":
		errors.append("Enemy must return to Patrol when the player is out of range, got state '%s' label '%s'" % [str(enemy.get("state")), label.text])
		_finish()
		return
	var x_return: float = enemy.global_position.x
	await _step(30)
	var return_dx: float = enemy.global_position.x - x_return
	checks["return_dx_half_second"] = snappedf(return_dx, 0.001)
	if return_dx < 0.65 or return_dx > 1.35:
		errors.append("Enemy must resume patrolling at 2.0 m/s (expected about 1.0 m in 0.5 s), moved %.3f m" % return_dx)

	_finish()
