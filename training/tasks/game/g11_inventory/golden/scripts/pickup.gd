extends Area3D

@export var item_id: String = "gold"
@export var amount: int = 1


func _ready() -> void:
	body_entered.connect(_on_body_entered)


func _on_body_entered(body: Node3D) -> void:
	if body.name != "Player":
		return
	var game: Node = get_parent()
	if game == null or not game.has_method("add_item"):
		return
	game.call("add_item", item_id, amount)
	set_deferred("monitoring", false)
	queue_free()
