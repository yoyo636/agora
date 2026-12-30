extends SceneTree

var errors: Array = []
var checks: Dictionary = {}


func _initialize() -> void:
	_run.call_deferred()


func _finish() -> void:
	print("ORACLE_RESULT " + JSON.stringify({"ok": errors.is_empty(), "checks": checks, "errors": errors}))
	quit(0 if errors.is_empty() else 1)


func _run() -> void:
	var packed: PackedScene = load("res://main.tscn") as PackedScene
	if packed == null:
		errors.append("res://main.tscn failed to load")
		_finish()
		return
	var level: Node = packed.instantiate()
	get_root().add_child(level)
	await process_frame
	checks["root_node"] = level.name
	var root3d := level as Node3D
	if root3d == null or level.name != "Level":
		errors.append("main.tscn root must be a Node3D named Level, got %s (%s)" % [level.name, level.get_class()])

	var crate: Node = level.find_child("Crate", true, false)
	checks["crate_node"] = crate != null
	if crate == null:
		errors.append("no node named Crate found under Level")
	else:
		var meshes: Array = crate.find_children("*", "MeshInstance3D", true, false)
		checks["crate_meshes"] = meshes.size()
		if meshes.is_empty():
			errors.append("Crate instance exposes no MeshInstance3D (was the GLB imported and instanced?)")
		else:
			var mesh_instance := meshes[0] as MeshInstance3D
			var aabb: AABB = mesh_instance.get_aabb()
			checks["crate_mesh_aabb_size"] = [aabb.size.x, aabb.size.y, aabb.size.z]
			if abs(aabb.size.x - 2.0) > 0.1 or abs(aabb.size.y - 2.0) > 0.1 or abs(aabb.size.z - 2.0) > 0.1:
				errors.append("instanced crate mesh AABB should be about 2 x 2 x 2, got %s" % [aabb.size.x, aabb.size.y, aabb.size.z])

	var collider: Node = level.find_child("CrateCollider", true, false)
	checks["collider_node"] = collider != null
	if collider == null:
		errors.append("no node named CrateCollider found under Level")
	else:
		var body := collider as StaticBody3D
		if body == null:
			errors.append("CrateCollider must be a StaticBody3D, got %s" % collider.get_class())
		else:
			checks["collider_position"] = [body.position.x, body.position.y, body.position.z]
			if not body.position.is_equal_approx(Vector3(0, 1, 0)):
				errors.append("CrateCollider must sit at (0, 1, 0), got %s" % body.position)
			var shapes: Array = body.find_children("*", "CollisionShape3D", true, false)
			checks["collider_shapes"] = shapes.size()
			if shapes.is_empty():
				errors.append("CrateCollider has no CollisionShape3D child")
			else:
				var shape = (shapes[0] as CollisionShape3D).shape
				if not (shape is BoxShape3D):
					errors.append("collider shape must be a BoxShape3D")
				else:
					var box := shape as BoxShape3D
					checks["collider_box_size"] = [box.size.x, box.size.y, box.size.z]
					if not box.size.is_equal_approx(Vector3(2, 2, 2)):
						errors.append("collision box must be 2 x 2 x 2, got %s" % box.size)

	_finish()
