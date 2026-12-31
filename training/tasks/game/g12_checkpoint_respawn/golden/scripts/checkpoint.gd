extends Area3D


func _ready() -> void:
	body_entered.connect(_on_body_entered)


func _on_body_entered(body: Node3D) -> void:
	if body.name != "Player":
		return
	var game: Node = get_parent()
	if game != null and game.has_method("activate_checkpoint"):
		game.call("activate_checkpoint", global_position)
