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


func _release_all() -> void:
	for action in ["move_left", "move_right", "jump"]:
		if Input.is_action_pressed(action):
			Input.action_release(action)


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

	var anim: AnimationPlayer = scene.find_child("Anim", true, false) as AnimationPlayer
	if anim == null:
		errors.append("main scene has no AnimationPlayer named Anim")
		_finish()
		return
	var visual: Node3D = scene.find_child("Visual", true, false) as Node3D
	if visual == null:
		errors.append("main scene has no Node3D named Visual")
		_finish()
		return
	var player: Node = scene.find_child("Player", true, false)
	if player == null:
		errors.append("main scene has no Player node")

	checks["has_idle"] = anim.has_animation("idle")
	checks["has_walk"] = anim.has_animation("walk")
	if not anim.has_animation("idle"):
		errors.append("Anim must have an animation named idle")
		_finish()
		return
	if not anim.has_animation("walk"):
		errors.append("Anim must have an animation named walk")
		_finish()
		return

	await _step(3)
	checks["initial_animation"] = anim.current_animation
	if anim.current_animation != "idle":
		errors.append("Anim must start on idle, got '%s'" % anim.current_animation)

	# hold move_right: should switch to walk and the clip should actually move Visual
	Input.action_press("move_right")
	await _step(4)
	checks["animation_while_right"] = anim.current_animation
	if anim.current_animation != "walk":
		errors.append("holding move_right must play walk, got '%s'" % anim.current_animation)
	var advanced: bool = false
	var moved: bool = false
	for i in 6000:
		await process_frame
		if anim.current_animation_position > 0.05 and anim.is_playing():
			advanced = true
		if abs(visual.position.y) > 0.02:
			moved = true
		if advanced and moved:
			break
	checks["walk_clip_advanced"] = advanced
	checks["visual_bobbed"] = moved
	if not advanced:
		errors.append("walk clip playhead did not advance while moving")
	if not moved:
		errors.append("walk clip must move Visual along Y (expected > 0.02)")

	# jump must not override the walk clip
	Input.action_press("jump")
	await _step(3)
	checks["animation_while_jump"] = anim.current_animation
	if anim.current_animation != "walk":
		errors.append("pressing jump must not change the animation while walking, got '%s'" % anim.current_animation)
	Input.action_release("jump")

	# left also walks
	Input.action_release("move_right")
	Input.action_press("move_left")
	await _step(4)
	checks["animation_while_left"] = anim.current_animation
	if anim.current_animation != "walk":
		errors.append("holding move_left must play walk, got '%s'" % anim.current_animation)

	# release everything: back to idle
	Input.action_release("move_left")
	_release_all()
	await _step(5)
	checks["animation_after_release"] = anim.current_animation
	if anim.current_animation != "idle":
		errors.append("releasing movement must return to idle, got '%s'" % anim.current_animation)

	_finish()
