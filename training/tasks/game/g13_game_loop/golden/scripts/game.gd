extends Node3D

var score: int = 0
var lives: int = 3
var over: bool = false

@onready var _label: Label = $UI/ScoreLabel
@onready var _player: CharacterBody3D = $Player


func _ready() -> void:
	_refresh()


func add_score(points: int) -> void:
	if over:
		return
	score += points
	_refresh()


func hit_hazard() -> void:
	if over:
		return
	lives -= 1
	if lives <= 0:
		over = true
		lives = 0
	_player.set_deferred("global_position", Vector3(0.0, 1.0, 0.0))
	_refresh()


func restart() -> void:
	score = 0
	lives = 3
	over = false
	_player.set_deferred("global_position", Vector3(0.0, 1.0, 0.0))
	_refresh()


func _refresh() -> void:
	if over:
		_label.text = "GAME OVER (Score: %d)" % score
	else:
		_label.text = "Score: %d | Lives: %d" % [score, lives]
