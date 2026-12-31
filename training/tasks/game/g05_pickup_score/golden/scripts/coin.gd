extends Area3D

signal picked_up(coin: Node3D, body: Node3D)

var _taken: bool = false


func _ready() -> void:
	body_entered.connect(_on_body_entered)


func _on_body_entered(body: Node3D) -> void:
	if _taken:
		return
	if body is CharacterBody3D and body.name == "Player":
		_taken = true
		set_deferred("monitoring", false)
		set_deferred("monitorable", false)
		picked_up.emit(self, body)
		queue_free()
