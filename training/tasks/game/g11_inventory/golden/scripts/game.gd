extends Node3D

var inventory: Dictionary = {}

@onready var _label: Label = $UI/InventoryLabel


func _ready() -> void:
	_update_label()


func count_of(item_id: String) -> int:
	return int(inventory.get(item_id, 0))


func add_item(item_id: String, count: int) -> void:
	if count <= 0:
		return
	inventory[item_id] = count_of(item_id) + count
	_update_label()


func use_item(item_id: String) -> bool:
	if count_of(item_id) <= 0:
		return false
	inventory[item_id] = count_of(item_id) - 1
	_update_label()
	return true


func _update_label() -> void:
	_label.text = "Gold: %d | Apple: %d" % [count_of("gold"), count_of("apple")]
