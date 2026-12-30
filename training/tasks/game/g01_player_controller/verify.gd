extends SceneTree

var errors: Array = []
var checks: Dictionary = {}


func _initialize() -> void:
	_run.call_deferred()


func _finish() -> void:
	print("ORACLE_RESULT " + JSON.stringify({"ok": errors.is_empty(), "checks": checks, "errors": errors}))
	quit(0 if errors.is_empty() else 1)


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

	# temporary floor underneath the player so is_on_floor() can become true
	var body := StaticBody3D.new()
	var shape := CollisionShape3D.new()
	var box := BoxShape3D.new()
	box.size = Vector3(20, 0.2, 20)
	shape.shape = box
	body.add_child(shape)
	body.position = Vector3(0, -0.1, 0)
	get_root().add_child(body)

	for i in 60:
		await physics_frame
	checks["on_floor"] = player.is_on_floor()
	if not player.is_on_floor():
		errors.append("player did not land on the test floor within 60 physics frames")

	# move right
	var start_x: float = player.global_position.x
	Input.action_press("move_right")
	for i in 20:
		await physics_frame
	Input.action_release("move_right")
	var moved_right: float = player.global_position.x - start_x
	checks["moved_right"] = moved_right
	if moved_right < 0.2:
		errors.append("move_right moved the player only %.3f m in 20 physics frames" % moved_right)

	for i in 30:
		await physics_frame
	var x_before_left: float = player.global_position.x
	Input.action_press("move_left")
	for i in 20:
		await physics_frame
	Input.action_release("move_left")
	var moved_left: float = player.global_position.x - x_before_left
	checks["moved_left"] = moved_left
	if moved_left > -0.2:
		errors.append("move_left moved the player only %.3f m in 20 physics frames" % moved_left)

	await physics_frame
	await physics_frame
	checks["idle_velocity_x"] = player.velocity.x
	if abs(player.velocity.x) > 0.05:
		errors.append("velocity.x must return to zero when no direction is held, got %.3f" % player.velocity.x)

	# jump
	var y_before: float = player.global_position.y
	Input.action_press("jump")
	await physics_frame
	await physics_frame
	Input.action_release("jump")
	var rising: bool = player.velocity.y > 0.5 or player.global_position.y > y_before
	checks["jump_velocity_y"] = player.velocity.y
	if not rising:
		errors.append("jump action did not make the player rise (velocity.y %.3f)" % player.velocity.y)
	for i in 120:
		await physics_frame
	checks["landed_again"] = player.is_on_floor()
	if not player.is_on_floor():
		errors.append("player never landed after the jump")

	_finish()
