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
	for action in ["move_left", "move_right", "jump", "dash"]:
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
	var player: CharacterBody3D = scene as CharacterBody3D
	if player == null:
		player = scene.find_child("Player", true, false) as CharacterBody3D
	if player == null:
		errors.append("main scene has no CharacterBody3D named Player")
		_finish()
		return
	checks["player_script"] = player.get_script() != null
	if player.get_script() == null:
		errors.append("Player has no script attached")

	# wide test floor so the player never runs off during the dash sequence
	var body := StaticBody3D.new()
	var shape := CollisionShape3D.new()
	var box := BoxShape3D.new()
	box.size = Vector3(60, 0.2, 60)
	shape.shape = box
	body.add_child(shape)
	body.position = Vector3(0, -0.1, 0)
	get_root().add_child(body)

	await _step(60)
	checks["on_floor"] = player.is_on_floor()
	if not player.is_on_floor():
		errors.append("player did not land on the test floor within 60 physics frames")
		_finish()
		return

	# --- dash: accelerates to dash_speed in the held direction ---
	Input.action_press("move_right")
	await _step(3)
	var x_dash_start: float = player.global_position.x
	Input.action_press("dash")
	await _step(2)
	Input.action_release("dash")
	checks["dash_speed_x"] = player.velocity.x
	if player.velocity.x < 15.0 * 0.8:
		errors.append("dash did not reach dash_speed (velocity.x=%.3f, expected >=12)" % player.velocity.x)
	await _step(10)
	var dash_dx: float = player.global_position.x - x_dash_start
	checks["dash_dx"] = dash_dx
	if dash_dx < 2.0:
		errors.append("dash moved the player only %.3f m in ~0.2 s (expected >=2.0)" % dash_dx)

	# --- cooldown: a second dash right after the first must be rejected ---
	await _step(5)
	Input.action_press("dash")
	await _step(2)
	Input.action_release("dash")
	checks["cooldown_velocity_x"] = player.velocity.x
	if player.velocity.x > 12.0:
		errors.append("dash restarted during cooldown (velocity.x=%.3f)" % player.velocity.x)

	# --- dash is available again after dash_cooldown (1.0 s) ---
	await _step(50)
	Input.action_press("dash")
	await _step(2)
	Input.action_release("dash")
	checks["redash_velocity_x"] = player.velocity.x
	if player.velocity.x < 15.0 * 0.8:
		errors.append("dash was not available again after cooldown (velocity.x=%.3f)" % player.velocity.x)
	Input.action_release("move_right")
	await _step(40)

	# --- coyote time: jumping just after leaving the floor still works ---
	checks["coyote_ground_before"] = player.is_on_floor()
	player.global_position.y += 0.05
	await physics_frame
	Input.action_press("jump")
	await _step(2)
	Input.action_release("jump")
	checks["coyote_velocity_y"] = player.velocity.y
	if player.velocity.y <= 0.5:
		errors.append("coyote jump failed: velocity.y=%.3f after leaving the floor briefly" % player.velocity.y)
	await _step(140)

	# --- after the coyote window expires, jumping in the air must be rejected ---
	checks["ground_before_expired"] = player.is_on_floor()
	player.global_position.y += 1.0
	await _step(20)
	var vy_before: float = player.velocity.y
	Input.action_press("jump")
	await _step(2)
	Input.action_release("jump")
	checks["expired_velocity_y"] = player.velocity.y
	if player.velocity.y > 0.5:
		errors.append("jump succeeded in mid-air after the coyote window expired (velocity.y=%.3f, before=%.3f)" % [player.velocity.y, vy_before])
	await _step(120)
	_finish()
