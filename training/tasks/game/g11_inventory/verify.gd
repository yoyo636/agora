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
		errors.append("InventoryLabel after %s must be '%s', got '%s'" % [context, want, label.text])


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

	for method in ["add_item", "use_item", "count_of"]:
		if not level.has_method(method):
			errors.append("Level root is missing method %s" % method)
			_finish()
			return

	var player: CharacterBody3D = level.find_child("Player", true, false) as CharacterBody3D
	if player == null:
		errors.append("main scene has no CharacterBody3D named Player")
		_finish()
		return
	var label: Label = level.find_child("InventoryLabel", true, false) as Label
	if label == null:
		errors.append("main scene has no Label named InventoryLabel")
		_finish()
		return
	var ui: CanvasLayer = level.find_child("UI", true, false) as CanvasLayer
	if ui == null:
		errors.append("main scene has no CanvasLayer named UI")
		_finish()
		return
	if level.find_child("Floor", true, false) == null:
		errors.append("main scene has no StaticBody3D named Floor")

	var pickups := {}
	for pickup_name in ["Gold_1", "Gold_2", "Apple_1"]:
		var area: Area3D = level.find_child(pickup_name, true, false) as Area3D
		if area == null:
			errors.append("main scene has no Area3D named %s" % pickup_name)
			continue
		var sphere: CollisionShape3D = null
		for child in area.get_children():
			if child is CollisionShape3D:
				sphere = child
				break
		if sphere == null or not (sphere.shape is SphereShape3D):
			errors.append("%s needs a CollisionShape3D with a SphereShape3D" % pickup_name)
		elif absf((sphere.shape as SphereShape3D).radius - 0.6) > 0.02:
			errors.append("%s collider must have radius 0.6, got %.2f" % [pickup_name, (sphere.shape as SphereShape3D).radius])
		pickups[pickup_name] = area
	if pickups.size() != 3:
		_finish()
		return

	_expect_label(label, "Gold: 0 | Apple: 0", "scene start")
	checks["count_unknown"] = level.call("count_of", "wood")
	if int(level.call("count_of", "wood")) != 0:
		errors.append("count_of must return 0 for unknown items, got %s" % str(level.call("count_of", "wood")))

	# Collect all three pickups by teleporting the player onto them
	player.set_physics_process(false)
	var order := [["Gold_1", "Gold: 5 | Apple: 0"], ["Gold_2", "Gold: 10 | Apple: 0"], ["Apple_1", "Gold: 10 | Apple: 1"]]
	for entry in order:
		var pickup_name: String = entry[0]
		var area: Area3D = pickups[pickup_name]
		player.global_position = area.global_position
		await _step(3)
		await process_frame
		_expect_label(label, entry[1], "collecting " + pickup_name)
		checks[pickup_name + "_freed"] = level.find_child(pickup_name, true, false) == null
		if level.find_child(pickup_name, true, false) != null:
			errors.append("%s must free itself after the player collects it" % pickup_name)

	checks["count_gold_after_pickups"] = int(level.call("count_of", "gold"))
	checks["count_apple_after_pickups"] = int(level.call("count_of", "apple"))
	if int(level.call("count_of", "gold")) != 10:
		errors.append("two gold pickups of 5 each must stack to 10, got %d" % int(level.call("count_of", "gold")))
	if int(level.call("count_of", "apple")) != 1:
		errors.append("the apple pickup must count 1, got %d" % int(level.call("count_of", "apple")))

	# Revisiting the first pickup spot must not count again
	player.global_position = Vector3(-2.0, 1.0, 0.0)
	await _step(4)
	_expect_label(label, "Gold: 10 | Apple: 1", "revisiting Gold_1 spot")
	if int(level.call("count_of", "gold")) != 10:
		errors.append("revisiting a collected pickup must not add gold again, got %d" % int(level.call("count_of", "gold")))

	# Consuming items one at a time
	checks["use_gold_first"] = bool(level.call("use_item", "gold"))
	_expect_label(label, "Gold: 9 | Apple: 1", "using one gold")
	if not bool(level.call("use_item", "gold")):
		errors.append("use_item('gold') must return true while gold remains")

	# Drain gold completely (9 left before this loop's first call consumed one -> 8 left)
	for i in 8:
		level.call("use_item", "gold")
	_expect_label(label, "Gold: 0 | Apple: 1", "draining gold")
	if int(level.call("count_of", "gold")) != 0:
		errors.append("gold count must be 0 after draining, got %d" % int(level.call("count_of", "gold")))
	checks["use_gold_empty"] = bool(level.call("use_item", "gold"))
	if bool(level.call("use_item", "gold")):
		errors.append("use_item('gold') must return false when gold is 0")
	_expect_label(label, "Gold: 0 | Apple: 1", "using gold while empty")

	checks["use_apple"] = bool(level.call("use_item", "apple"))
	_expect_label(label, "Gold: 0 | Apple: 0", "using the apple")
	checks["use_apple_empty"] = bool(level.call("use_item", "apple"))
	if bool(level.call("use_item", "apple")):
		errors.append("use_item('apple') must return false when apple is 0")
	_expect_label(label, "Gold: 0 | Apple: 0", "using apple while empty")

	# Direct add_item and guards
	level.call("add_item", "gold", 7)
	_expect_label(label, "Gold: 7 | Apple: 0", "adding 7 gold")
	level.call("add_item", "apple", 2)
	_expect_label(label, "Gold: 7 | Apple: 2", "adding 2 apples")
	level.call("add_item", "gold", 0)
	level.call("add_item", "gold", -3)
	level.call("add_item", "apple", -1)
	_expect_label(label, "Gold: 7 | Apple: 2", "ignoring zero and negative counts")
	checks["count_gold_final"] = int(level.call("count_of", "gold"))
	checks["count_apple_final"] = int(level.call("count_of", "apple"))
	if int(level.call("count_of", "gold")) != 7 or int(level.call("count_of", "apple")) != 2:
		errors.append("zero or negative add_item counts must be ignored, got gold %d apple %d" % [int(level.call("count_of", "gold")), int(level.call("count_of", "apple"))])

	_finish()
