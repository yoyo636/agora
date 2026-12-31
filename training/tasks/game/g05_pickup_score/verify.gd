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
	var scene: Node = packed.instantiate()
	get_root().add_child(scene)
	var player: CharacterBody3D = scene.find_child("Player", true, false) as CharacterBody3D
	if player == null:
		errors.append("main scene has no CharacterBody3D named Player")
		_finish()
		return
	var label: Label = scene.find_child("ScoreLabel", true, false) as Label
	if label == null:
		errors.append("main scene has no Label named ScoreLabel")
		_finish()
		return
	checks["initial_text"] = label.text
	if label.text != "Score: 0":
		errors.append("ScoreLabel must start at 'Score: 0', got '%s'" % label.text)

	var found: Array = scene.find_children("Coin*", "Area3D", true, false)
	checks["coin_count"] = found.size()
	if found.size() != 3:
		errors.append("expected 3 Area3D coins named Coin1..Coin3, found %d" % found.size())
		_finish()
		return
	var coins: Array = found.duplicate()
	coins.sort_custom(func(a, b): return a.global_position.x < b.global_position.x)
	var coin_xs: Array = []
	for c in coins:
		coin_xs.append(c.global_position.x)

	var expected_x := [1.0, 3.0, 5.0]
	for i in coins.size():
		var coin = coins[i]
		if abs(coin_xs[i] - expected_x[i]) > 0.01:
			errors.append("coin %d must be at x=%.0f, found %.2f" % [i + 1, expected_x[i], coin_xs[i]])
		player.global_position = Vector3(expected_x[i], 1.0, 0.0)
		player.velocity = Vector3.ZERO
		await _step(5)
		var want: String = "Score: %d" % (i + 1)
		checks["text_after_%d" % (i + 1)] = label.text
		if label.text != want:
			errors.append("after touching coin %d ScoreLabel should be '%s', got '%s'" % [i + 1, want, label.text])
		if is_instance_valid(coin):
			errors.append("coin %d was not freed after being picked up" % (i + 1))

	# revisit the first pickup spot: no double count, score stays at 3
	player.global_position = Vector3(1.0, 1.0, 0.0)
	await _step(5)
	checks["text_after_revisit"] = label.text
	if label.text != "Score: 3":
		errors.append("revisiting a pickup spot changed the score to '%s'" % label.text)
	_finish()
