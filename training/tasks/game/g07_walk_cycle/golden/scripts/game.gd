extends Node3D

@onready var anim: AnimationPlayer = $Anim


func _ready() -> void:
	var library: AnimationLibrary = AnimationLibrary.new()
	library.add_animation("idle", _bob(0.03, 1.0))
	library.add_animation("walk", _bob(0.12, 0.4))
	anim.add_animation_library("", library)
	anim.play("idle")


func _bob(amp: float, length: float) -> Animation:
	var clip: Animation = Animation.new()
	clip.length = length
	clip.loop_mode = Animation.LOOP_LINEAR
	var track: int = clip.add_track(Animation.TYPE_VALUE)
	clip.track_set_path(track, "Visual:position")
	clip.track_insert_key(track, 0.0, Vector3.ZERO)
	clip.track_insert_key(track, length * 0.5, Vector3(0.0, amp, 0.0))
	clip.track_insert_key(track, length, Vector3.ZERO)
	return clip


func _process(_delta: float) -> void:
	var moving: bool = Input.is_action_pressed("move_left") or Input.is_action_pressed("move_right")
	var want: String = "walk" if moving else "idle"
	if anim.current_animation != want:
		anim.play(want)
