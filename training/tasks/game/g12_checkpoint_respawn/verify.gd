extends SceneTree

const KILL_CENTER := Vector3(0.0, -3.0, 0.0)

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


func _expect_labels(lives_label: Label, status_label: Label, lives: int, status: String, context: String) -> void:
	var want: String = "Lives: %d" % lives
	checks["lives_label_" + context] = lives_label.text
	checks["status_label_" + context] = status_label.text
	if lives_label.text != want:
		errors.append("LivesLabel after %s must be '%s', got '%s'" % [context, want, lives_label.text])
	if status_label.text != status:
		errors.append("StatusLabel after %s must be '%s', got '%s'" % [context, status, status_label.text])


func _place(player: CharacterBody3D, position: Vector3) -> void:
	player.velocity = Vector3.ZERO
	player.global_position = position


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

	if not game.has_method("activate_checkpoint"):
		errors.append("Game root is missing activate_checkpoint(point)")
		_finish()
		return

	var player: CharacterBody3D = game.find_child("Player", true, false) as CharacterBody3D
	if player == null:
		errors.append("main scene has no CharacterBody3D named Player")
		_finish()
		return
	var lives_label: Label = game.find_child("LivesLabel", true, false) as Label
	if lives_label == null:
		errors.append("main scene has no Label named LivesLabel")
		_finish()
		return
	var status_label: Label = game.find_child("StatusLabel", true, false) as Label
	if status_label == null:
		errors.append("main scene has no Label named StatusLabel")
		_finish()
		return
	var ui: CanvasLayer = game.find_child("UI", true, false) as CanvasLayer
	if ui == null:
		errors.append("main scene has no CanvasLayer named UI")
		_finish()
		return
	if game.find_child("Floor", true, false) == null:
		errors.append("main scene has no StaticBody3D named Floor")

	for checkpoint_name in ["Checkpoint_1", "Checkpoint_2"]:
		var area: Area3D = game.find_child(checkpoint_name, true, false) as Area3D
		if area == null:
			errors.append("main scene has no Area3D named %s" % checkpoint_name)
			continue
		var shape: CollisionShape3D = null
		for child in area.get_children():
			if child is CollisionShape3D:
				shape = child
				break
		if shape == null or not (shape.shape is SphereShape3D):
			errors.append("%s needs a CollisionShape3D with a SphereShape3D" % checkpoint_name)
		elif absf((shape.shape as SphereShape3D).radius - 0.6) > 0.02:
			errors.append("%s collider must have radius 0.6, got %.2f" % [checkpoint_name, (shape.shape as SphereShape3D).radius])
	var kill_zone: Area3D = game.find_child("KillZone", true, false) as Area3D
	if kill_zone == null:
		errors.append("main scene has no Area3D named KillZone")
		_finish()
		return
	var kill_shape: CollisionShape3D = null
	for child in kill_zone.get_children():
		if child is CollisionShape3D:
			kill_shape = child
			break
	if kill_shape == null or not (kill_shape.shape is BoxShape3D):
		errors.append("KillZone needs a CollisionShape3D with a BoxShape3D")

	if not ("lives" in game) or not ("game_over" in game) or not ("respawn_point" in game):
		errors.append("Game root must expose public lives, game_over and respawn_point")
		_finish()
		return
	checks["lives_initial"] = int(game.get("lives"))
	checks["game_over_initial"] = bool(game.get("game_over"))
	checks["respawn_point_initial"] = str(game.get("respawn_point"))
	if int(game.get("lives")) != 3:
		errors.append("lives must start at 3, got %d" % int(game.get("lives")))
	if bool(game.get("game_over")):
		errors.append("game_over must start false")
	var initial_point: Vector3 = game.get("respawn_point")
	if initial_point.distance_to(Vector3(0.0, 1.0, 0.0)) > 0.05:
		errors.append("respawn_point must start at (0, 1, 0), got %s" % [initial_point])
	_expect_labels(lives_label, status_label, 3, "Playing", "scene start")

	if absf(player.global_position.x) > 0.05 or absf(player.global_position.z) > 0.05 or absf(player.global_position.y - 1.0) > 0.05:
		errors.append("Player must start at (0, 1, 0), got %s" % [player.global_position])

	# Let the player settle on the floor
	await _step(20)
	checks["player_settled_y"] = snappedf(player.global_position.y, 0.001)
	if player.global_position.y < 0.8 or player.global_position.y > 1.05:
		errors.append("Player must land on the Floor near Y = 0.9, got Y = %.3f" % player.global_position.y)

	# --- first fall: lives 3 -> 2, respawn at the start point ---
	_place(player, KILL_CENTER)
	await _step(4)
	checks["lives_after_first_fall"] = int(game.get("lives"))
	checks["pos_after_first_fall"] = [snappedf(player.global_position.x, 0.01), snappedf(player.global_position.y, 0.01), snappedf(player.global_position.z, 0.01)]
	if int(game.get("lives")) != 2:
		errors.append("first fall must leave 2 lives, got %d" % int(game.get("lives")))
	if absf(player.global_position.x) > 0.15 or absf(player.global_position.z) > 0.15:
		errors.append("first fall must respawn at the start point (0, 1, 0), got %s" % [player.global_position])
	if player.global_position.y < 0.8 or player.global_position.y > 1.05:
		errors.append("respawn must put the player back at spawn height, got Y = %.3f" % player.global_position.y)
	_expect_labels(lives_label, status_label, 2, "Playing", "first fall")
	if bool(game.get("game_over")):
		errors.append("game must not be over with lives remaining")

	# --- activate Checkpoint_1, then fall again ---
	_place(player, Vector3(2.0, 1.0, 0.0))
	await _step(4)
	checks["respawn_point_after_checkpoint_1"] = str(game.get("respawn_point"))
	var point_1: Vector3 = game.get("respawn_point")
	if point_1.distance_to(Vector3(2.0, 1.0, 0.0)) > 0.05:
		errors.append("Checkpoint_1 must set respawn_point to (2, 1, 0), got %s" % [point_1])

	_place(player, KILL_CENTER)
	await _step(4)
	checks["lives_after_second_fall"] = int(game.get("lives"))
	checks["pos_after_second_fall"] = [snappedf(player.global_position.x, 0.01), snappedf(player.global_position.y, 0.01), snappedf(player.global_position.z, 0.01)]
	if int(game.get("lives")) != 1:
		errors.append("second fall must leave 1 life, got %d" % int(game.get("lives")))
	if absf(player.global_position.x - 2.0) > 0.15 or absf(player.global_position.z) > 0.15:
		errors.append("second fall must respawn at Checkpoint_1 (2, 1, 0), got %s" % [player.global_position])
	if player.global_position.y < 0.8 or player.global_position.y > 1.05:
		errors.append("respawn at Checkpoint_1 must put the player at Y = 1, got %.3f" % player.global_position.y)
	_expect_labels(lives_label, status_label, 1, "Playing", "second fall")

	# --- activate Checkpoint_2, then the last fall ---
	_place(player, Vector3(5.0, 1.0, 0.0))
	await _step(4)
	var point_2: Vector3 = game.get("respawn_point")
	checks["respawn_point_after_checkpoint_2"] = str(point_2)
	if point_2.distance_to(Vector3(5.0, 1.0, 0.0)) > 0.05:
		errors.append("Checkpoint_2 must set respawn_point to (5, 1, 0), got %s" % [point_2])

	_place(player, KILL_CENTER)
	await _step(6)
	checks["lives_after_last_fall"] = int(game.get("lives"))
	checks["game_over_after_last_fall"] = bool(game.get("game_over"))
	checks["pos_after_last_fall"] = [snappedf(player.global_position.x, 0.01), snappedf(player.global_position.y, 0.01), snappedf(player.global_position.z, 0.01)]
	checks["player_processing_after_game_over"] = player.is_physics_processing()
	if int(game.get("lives")) != 0:
		errors.append("last fall must leave 0 lives, got %d" % int(game.get("lives")))
	if not bool(game.get("game_over")):
		errors.append("game_over must be true when the last life is lost")
	if player.global_position.y > -2.0:
		errors.append("with no lives left the player must not respawn, got %s" % [player.global_position])
	if player.is_physics_processing():
		errors.append("the player must stop processing after Game Over")
	_expect_labels(lives_label, status_label, 0, "Game Over", "last fall")

	# --- further falls are ignored once the game is over ---
	var frozen_before: Vector3 = player.global_position
	_place(player, KILL_CENTER)
	await _step(6)
	checks["lives_after_extra_fall"] = int(game.get("lives"))
	checks["game_over_after_extra_fall"] = bool(game.get("game_over"))
	checks["pos_after_extra_fall"] = [snappedf(player.global_position.x, 0.01), snappedf(player.global_position.y, 0.01), snappedf(player.global_position.z, 0.01)]
	if int(game.get("lives")) != 0:
		errors.append("KillZone entries after Game Over must not change lives, got %d" % int(game.get("lives")))
	if absf(player.global_position.x - KILL_CENTER.x) > 0.6 or absf(player.global_position.z - KILL_CENTER.z) > 0.6 or absf(player.global_position.y - frozen_before.y) > 1.0:
		errors.append("KillZone entries after Game Over must be ignored, player moved to %s" % [player.global_position])
	_expect_labels(lives_label, status_label, 0, "Game Over", "extra fall")

	_finish()
