extends Node3D

const SAVE_PATH := "user://save.json"

var score: int = 0

@onready var player: CharacterBody3D = $Player
@onready var score_label: Label = $UI/ScoreLabel


func _ready() -> void:
	_update_label()


func _update_label() -> void:
	score_label.text = "Score: %d" % score


func save_game() -> void:
	var data := {
		"version": 1,
		"player": {
			"x": player.global_position.x,
			"y": player.global_position.y,
			"z": player.global_position.z,
		},
		"score": score,
	}
	var handle := FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	if handle == null:
		return
	handle.store_string(JSON.stringify(data))
	handle.close()


func load_game() -> bool:
	if not FileAccess.file_exists(SAVE_PATH):
		return false
	var handle := FileAccess.open(SAVE_PATH, FileAccess.READ)
	if handle == null:
		return false
	var parsed = JSON.parse_string(handle.get_as_text())
	handle.close()
	if typeof(parsed) != TYPE_DICTIONARY:
		return false
	var p = parsed.get("player", null)
	if typeof(p) != TYPE_DICTIONARY:
		return false
	if not (p.has("x") and p.has("y") and p.has("z")):
		return false
	if not parsed.has("score"):
		return false
	player.global_position = Vector3(float(p["x"]), float(p["y"]), float(p["z"]))
	player.velocity = Vector3.ZERO
	score = int(parsed["score"])
	_update_label()
	return true
