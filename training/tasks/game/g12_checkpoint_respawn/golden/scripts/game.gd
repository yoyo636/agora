extends Node3D

var lives: int = 3
var game_over: bool = false
var respawn_point: Vector3 = Vector3(0.0, 1.0, 0.0)

@onready var _player: CharacterBody3D = $Player
@onready var _lives_label: Label = $UI/LivesLabel
@onready var _status_label: Label = $UI/StatusLabel


func _ready() -> void:
	$KillZone.body_entered.connect(_on_kill_zone_body_entered)
	_update_hud()


func activate_checkpoint(point: Vector3) -> void:
	if game_over:
		return
	respawn_point = point


func _on_kill_zone_body_entered(body: Node3D) -> void:
	if game_over or body != _player:
		return
	lives = maxi(lives - 1, 0)
	_player.velocity = Vector3.ZERO
	if lives <= 0:
		game_over = true
		_player.set_physics_process(false)
		_update_hud()
		return
	_player.global_position = respawn_point
	_update_hud()


func _update_hud() -> void:
	_lives_label.text = "Lives: %d" % lives
	_status_label.text = "Game Over" if game_over else "Playing"
