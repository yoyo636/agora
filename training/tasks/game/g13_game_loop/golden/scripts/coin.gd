extends Area3D


func _ready() -> void:
	body_entered.connect(_on_body_entered)


func _on_body_entered(body: Node3D) -> void:
	if body.name != "Player":
		return
	var game: Node = get_parent()
	if game == null or not game.has_method("add_score"):
		return
	if bool(game.get("over")):
		return
	game.call("add_score", 1)
	set_deferred("monitoring", false)
	queue_free()
